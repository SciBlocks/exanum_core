"""Catalogue d'outils + chargement runtime.

Ce module est la **couche serveur** de la trilogie catalogue / prefs / chat agentique :
  - lit le YAML catalogue (tools_config.yaml) — source de vérité côté serveur
  - introspecte les fonctions Python déclarées (via slapsci.utils.tool_manager)
  - expose à la fois le catalogue typé (pour l'API /tools/catalog) et le toolset
    exécutable (pour la boucle tool-call de /chat/stream)
  - reload à la demande (appelé à chaque /chat/stream pour voir les modifs admin
    du YAML sans redémarrage)

Pour l'historique de conception : voir Memory_architecture.md (étape 1) et
UI_evolution.md (axe entrées guidées + trust surface).
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

import platform_backend
from slapsci.utils.tool_manager import (
    ToolRegistry,
    convert_to_openai_format,
    create_tool_from_function,
)

log = logging.getLogger(__name__)

# The catalogue YAML lives on the central server, at the root of the backend
# project (platform-server/backend/). Anchored on the PACKAGE, not on this
# module: counting `.parent`s from `__file__` broke the day this module moved
# into a sub-package, and the catalogue silently came back empty.
_BACKEND_ROOT = Path(platform_backend.__file__).resolve().parents[2]
_CONFIG_PATH = _BACKEND_ROOT / "tools_config.yaml"


# ── Modèles typés du catalogue ────────────────────────────────────────────
# On utilise des dataclasses (pas Pydantic) parce qu'on n'a pas besoin
# de validation HTTP côté backend interne — pour l'API on les sérialise
# en dict via to_public_dict().

@dataclass
class FunctionEntry:
    """Une fonction exposable à l'intérieur d'un module tool."""
    name: str
    default_enabled: bool = True
    description: str = ""


@dataclass
class CatalogEntry:
    """Une entrée du catalogue — chat_tool / memory / apptainer."""
    id: str
    kind: str                              # "chat_tool" | "memory" | "apptainer"
    category: str
    display_name: str
    icon: str = ""
    description: str = ""
    default_enabled: bool = False
    requires_role: list[str] | None = None  # None = accessible à tous

    # chat_tool / memory
    module: str | None = None
    functions: list[FunctionEntry] = field(default_factory=list)
    config_schema: dict = field(default_factory=dict)
    expose_as: str | None = None           # alias LLM (memory uniquement)
    env: dict[str, str] = field(default_factory=dict)

    # memory
    origin: str | None = None              # "standalone" | "linked_to_apptainer"
    linked_apptainer: str | None = None    # id d'apptainer si linked

    # apptainer
    sidecar_name: str | None = None
    has_memory_pack: bool = False
    memory_id: str | None = None

    def to_public_dict(self) -> dict:
        """Forme JSON renvoyée par GET /tools/catalog (frontend-friendly)."""
        out: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "category": self.category,
            "display_name": self.display_name,
            "icon": self.icon,
            "description": self.description,
            "default_enabled": self.default_enabled,
            "requires_role": self.requires_role,
            "config_schema": self.config_schema,
        }
        if self.kind in ("chat_tool", "memory"):
            out["functions"] = [
                {"name": f.name, "default_enabled": f.default_enabled, "description": f.description}
                for f in self.functions
            ]
            out["expose_as"] = self.expose_as
        if self.kind == "memory":
            out["origin"] = self.origin
            out["linked_apptainer"] = self.linked_apptainer
        if self.kind == "apptainer":
            out["sidecar_name"] = self.sidecar_name
            out["has_memory_pack"] = self.has_memory_pack
            out["memory_id"] = self.memory_id
        return out


@dataclass
class Catalog:
    """Le catalogue chargé : entries + options globales."""
    entries: list[CatalogEntry]
    options: dict

    def by_id(self, entry_id: str) -> CatalogEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    def filter_by_roles(self, user_roles: list[str]) -> "Catalog":
        """Renvoie un catalogue filtré : retire les entrées dont requires_role
        n'est pas satisfait par les rôles de l'user.
        Convention : requires_role=None ou [] → accessible à tous.
        Sinon : il faut au moins un rôle commun (intersection non vide).
        """
        filtered = []
        for e in self.entries:
            if not e.requires_role:
                filtered.append(e)
                continue
            if set(e.requires_role) & set(user_roles):
                filtered.append(e)
        return Catalog(entries=filtered, options=self.options)

    @property
    def max_iterations(self) -> int:
        return int(self.options.get("max_tool_iterations", 15))


# ── Toolset exécutable (registry + schémas) ──────────────────────────────
# AgenticToolset est ce qui est passé à OpenAI dans tools=[...] et utilisé
# pour exécuter les tool-calls. Il dérive du Catalog filtré par les prefs user.

@dataclass
class AgenticToolset:
    schemas: list[dict]                   # tools=[...] format OpenAI chat.completions
    registry: ToolRegistry                # dispatch sync/async des fonctions
    options: dict

    @property
    def enabled(self) -> bool:
        return bool(self.schemas)

    @property
    def max_iterations(self) -> int:
        return int(self.options.get("max_tool_iterations", 15))

    async def execute(self, name: str, arguments: dict) -> Any:
        return await self.registry.execute(name, arguments)


# ── Helpers internes ─────────────────────────────────────────────────────

def _resolve_placeholders(value: str, config_path: Path) -> str:
    """Résout {here} et {workdir} dans une valeur de config (env vars notamment)."""
    here = str(config_path.parent)
    workdir = os.environ.get("CODING_WORKDIR", str(Path.cwd()))
    return str(value).replace("{here}", here).replace("{workdir}", workdir)


def _apply_env(env: dict[str, str], config_path: Path) -> None:
    """Applique des env vars résolues dans os.environ.
    Utilisé avant import du module pour les libs qui lisent l'env à l'import.
    """
    for key, raw in env.items():
        os.environ[key] = _resolve_placeholders(raw, config_path)


def _import_module(module_path: str, file_path: str | None, config_path: Path):
    """Importe un module Python — soit par chemin de fichier, soit par nom.
    Le pattern du loader d'agent-slapsci, simplifié.
    """
    if file_path or (module_path and (module_path.startswith("/") or module_path.endswith(".py"))):
        raw = file_path or module_path
        path = Path(_resolve_placeholders(raw, config_path)).resolve()
        # Walk up to find package root (jusqu'au premier dossier sans __init__.py)
        pkg_root = path.parent
        while (pkg_root / "__init__.py").exists():
            pkg_root = pkg_root.parent
        if str(pkg_root) not in sys.path:
            sys.path.insert(0, str(pkg_root))
        spec = importlib.util.spec_from_file_location("_tool_module", path)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module
    return importlib.import_module(module_path)


def _to_chat_completions_tool(schema: dict) -> dict:
    """slapsci émet {type, name, description, parameters} ; OpenAI attend
    {type, function: {...}}. On wrappe.
    """
    if "function" in schema:
        return schema
    return {
        "type": schema.get("type", "function"),
        "function": {
            "name": schema.get("name"),
            "description": schema.get("description", ""),
            "parameters": schema.get("parameters", {"type": "object", "properties": {}}),
        },
    }


def _function_alias(func: Callable, alias: str) -> Callable:
    """Crée un alias (nom + docstring) pour une fonction sans la dupliquer.
    Utilisé pour `expose_as` côté memory : la même `query_memory` est exposée
    sous différents noms (query_diamond, query_hpc_centers…) avec une description
    spécifique pour aider le LLM à choisir la bonne mémoire.
    """
    import functools

    @functools.wraps(func)
    def aliased(*args, **kwargs):
        return func(*args, **kwargs)

    aliased.__name__ = alias
    return aliased


# ── Chargement du catalogue depuis le YAML ───────────────────────────────

def _parse_function_entry(raw: dict) -> FunctionEntry:
    return FunctionEntry(
        name=raw["name"],
        default_enabled=raw.get("default_enabled", True),
        description=raw.get("description", ""),
    )


def _parse_catalog_entry(raw: dict) -> CatalogEntry:
    fns = [_parse_function_entry(f) for f in raw.get("functions", []) or []]
    return CatalogEntry(
        id=raw["id"],
        kind=raw["kind"],
        category=raw.get("category", "other"),
        display_name=raw.get("display_name", raw["id"]),
        icon=raw.get("icon", ""),
        description=raw.get("description", ""),
        default_enabled=raw.get("default_enabled", False),
        requires_role=raw.get("requires_role"),
        module=raw.get("module"),
        functions=fns,
        config_schema=raw.get("config_schema", {}) or {},
        expose_as=raw.get("expose_as"),
        env=raw.get("env", {}) or {},
        origin=raw.get("origin"),
        linked_apptainer=raw.get("linked_apptainer"),
        sidecar_name=raw.get("sidecar_name"),
        has_memory_pack=raw.get("has_memory_pack", False),
        memory_id=raw.get("memory_id"),
    )


def load_catalog(config_path: Path | None = None) -> Catalog:
    """Charge et parse le catalogue. Pas d'effet de bord (pas d'import des modules
    Python à ce stade — c'est la responsabilité de build_toolset()).
    Re-appelable à chaud — le YAML est la source de vérité.

    config_path est résolu à chaque appel (pas un default param figé) pour
    permettre aux tests de monkey-patcher tools._CONFIG_PATH.
    """
    if config_path is None:
        config_path = _CONFIG_PATH
    if not config_path.exists():
        log.warning("tools_config.yaml not found at %s — empty catalog", config_path)
        return Catalog(entries=[], options={})
    raw = yaml.safe_load(config_path.read_text()) or {}
    options = raw.get("options") or {}
    entries_raw = raw.get("catalog") or []
    entries = [_parse_catalog_entry(e) for e in entries_raw]
    return Catalog(entries=entries, options=options)


# ── Construction du toolset exécutable selon les sélections user ─────────

@dataclass
class UserSelection:
    """Décrit ce que l'user a activé pour un id donné — sera typiquement
    construit depuis le JSON prefs (platform_backend.stores.prefs).
    """
    enabled: bool
    enabled_functions: list[str] | None = None  # None = utiliser default_enabled du catalogue
    options: dict = field(default_factory=dict)
    # Les api_keys ne passent PAS par ce chemin : elles sont injectées en env vars
    # par le caller (chat.py) via platform_backend.stores.secrets.


def build_toolset(
    catalog: Catalog,
    selections: dict[str, UserSelection],
    config_path: Path | None = None,
) -> AgenticToolset:
    """Construit un AgenticToolset (schemas + registry exécutable) à partir
    du catalogue et des sélections user. N'importe que les modules nécessaires.

    Règles :
      - Une entry kind=chat_tool ou kind=memory dont l'id n'est pas dans selections
        OU dont selections[id].enabled est False → ignorée.
      - Pour les fonctions : si selections[id].enabled_functions est None,
        on prend les fonctions avec default_enabled=True ; sinon on prend
        l'intersection avec les fonctions déclarées dans le catalogue.
      - kind=apptainer : pas de tool LLM, on ignore ici (géré ailleurs).
    """
    if config_path is None:
        config_path = _CONFIG_PATH
    universal: list = []
    registry = ToolRegistry()

    for entry in catalog.entries:
        if entry.kind not in ("chat_tool", "memory"):
            continue
        sel = selections.get(entry.id)
        if sel is None or not sel.enabled:
            continue

        # Env vars (mémoires surtout) — appliquées avant import, pour les libs
        # qui lisent os.environ à l'import. Globales par design (always-on-memory
        # cache son agent par db_path, donc plusieurs mémoires cohabitent OK).
        if entry.env:
            _apply_env(entry.env, config_path)

        if not entry.module:
            log.warning("Entry %s has no module — skipping", entry.id)
            continue

        try:
            module = _import_module(entry.module, None, config_path)
        except Exception as exc:
            log.error("Failed to import %s for entry %s: %s", entry.module, entry.id, exc)
            continue

        # Détermine les fonctions actives.
        if sel.enabled_functions is not None:
            wanted = set(sel.enabled_functions)
        else:
            wanted = {f.name for f in entry.functions if f.default_enabled}

        for fn_entry in entry.functions:
            if fn_entry.name not in wanted:
                continue
            try:
                func = getattr(module, fn_entry.name)
            except AttributeError:
                log.warning("Function %s not found in %s", fn_entry.name, entry.module)
                continue

            # Alias (memory uniquement — expose_as) : on enregistre la fonction
            # sous un nom sémantique pour aider le LLM à choisir la bonne mémoire.
            if entry.kind == "memory" and entry.expose_as:
                aliased = _function_alias(func, entry.expose_as)
                # Le docstring d'origine est conservé par functools.wraps,
                # mais on veut surcharger la description pour le LLM avec celle
                # de l'entrée catalogue (plus informative que "query_memory").
                aliased.__doc__ = entry.description or func.__doc__
                tool = create_tool_from_function(aliased)
                # create_tool_from_function lit __name__ → c'est l'alias.
                universal.append(tool)
                registry.register(entry.expose_as, aliased)
            else:
                universal.append(create_tool_from_function(func))
                registry.register(func.__name__, func)

    schemas = [_to_chat_completions_tool(t) for t in convert_to_openai_format(universal)] if universal else []
    return AgenticToolset(schemas=schemas, registry=registry, options=catalog.options)


# ── API "rétro-compatible" pour les usages existants (lifespan, /chat/stream) ──
# Avant cette refonte, /chat/stream lisait un toolset global cached.
# Maintenant le toolset est construit per-request (selon prefs user) — donc
# get_toolset() est essentiellement un fallback pour les tests/compat.
# La vraie entrée est build_toolset(load_catalog(), selections).

_default_selections_cache: dict[str, UserSelection] | None = None
_toolset: AgenticToolset | None = None


def _default_selections(catalog: Catalog) -> dict[str, UserSelection]:
    """Construit des sélections "tout-default" depuis le catalogue : chaque entry
    avec default_enabled=True est activée, les fonctions par défaut prises.
    Sert de fallback si pas de prefs user (ou pour les tests).
    """
    out: dict[str, UserSelection] = {}
    for e in catalog.entries:
        if e.kind not in ("chat_tool", "memory"):
            continue
        if e.default_enabled:
            out[e.id] = UserSelection(enabled=True, enabled_functions=None)
    return out


async def load_toolset() -> AgenticToolset:
    """Chargé au lifespan. Construit un toolset par défaut (sans prefs user)
    pour que le serveur démarre fonctionnel. Les requêtes /chat/stream
    surcharge ensuite avec les prefs réelles du user.
    """
    global _toolset
    if _toolset is not None:
        return _toolset
    catalog = load_catalog()
    selections = _default_selections(catalog)
    _toolset = build_toolset(catalog, selections)
    log.info(
        "Loaded default toolset: %d tools (%s)",
        len(_toolset.schemas),
        ", ".join(sorted(_toolset.registry.get_tool_names())),
    )
    return _toolset


def get_toolset() -> AgenticToolset:
    """Toolset par défaut (fallback). Pour le filtrage par user, voir build_toolset()."""
    if _toolset is None:
        return AgenticToolset(schemas=[], registry=ToolRegistry(), options={})
    return _toolset
