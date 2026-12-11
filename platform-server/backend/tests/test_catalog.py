"""Tests des endpoints catalogue + prefs + secrets + audit + filtrage chat."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from slapsci.utils.tool_manager import ToolRegistry, create_tool_from_function

from platform_backend.packs import tools as tools_module
from platform_backend.core.config import get_settings
from platform_backend.core.llm import get_chat_client
from platform_backend.main import create_app
from platform_backend.core.server_config import load_server_config


# ── Fixture environnement ───────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch):
    cfg_path = tmp_path / "server_config.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "slapsci_server": {
                    "base_url": "http://unused",
                    "api_key": "unused",
                    "model": "anthropic/claude-test",
                },
                "chat": {"system_prompt": "test", "max_history_messages": 4},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PLATFORM_SERVER_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("PLATFORM_PROVENANCE_ROOT", str(tmp_path / "provenance"))
    monkeypatch.setenv("PLATFORM_PREFERENCES_ROOT", str(tmp_path / "preferences"))
    monkeypatch.setenv("PLATFORM_SECRETS_ROOT", str(tmp_path / "secrets"))
    monkeypatch.setenv("PLATFORM_AUDIT_ROOT", str(tmp_path / "audit"))
    load_server_config.cache_clear()
    get_chat_client.cache_clear()
    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()
    yield


def _client() -> TestClient:
    app = create_app()
    # Pas besoin de fake LLM client pour ces tests (on ne touche pas /chat/stream).
    return TestClient(app)


def _auth_header(client: TestClient) -> dict:
    token = client.get("/auth/dev-token").json()["token"]
    return {"Authorization": f"Bearer {token}"}


# ── /tools/catalog ──────────────────────────────────────────────────────

def test_catalog_returns_visible_entries() -> None:
    client = _client()
    resp = client.get("/tools/catalog", headers=_auth_header(client))
    assert resp.status_code == 200
    body = resp.json()
    assert "entries" in body and "options" in body
    ids = [e["id"] for e in body["entries"]]
    # OPTIMADE est default_enabled & sans role → visible pour devuser (numerician).
    assert "materials.optimade" in ids
    assert "memory.diamond" in ids


def test_catalog_no_longer_declares_pack_containers() -> None:
    """Le conteneur d'un pack n'a pas de seconde déclaration ici.

    `apptainer.qe` et `memory.qe_usage` vivaient dans ce catalogue en doublon de
    packs/quantum_espresso/config.yaml, avec un tag `latest` là où le pack porte
    un digest mesuré. Ce test tient la porte fermée : c'est le genre d'entrée
    qu'on rajoute sans y penser parce que c'est le fichier où l'on est déjà.
    """
    client = _client()
    ids = {e["id"] for e in client.get("/tools/catalog", headers=_auth_header(client)).json()["entries"]}
    assert "apptainer.qe" not in ids
    assert "memory.qe_usage" not in ids


def test_catalog_requires_auth() -> None:
    client = _client()
    assert client.get("/tools/catalog").status_code == 401


def test_catalog_filters_role_gated_entry(monkeypatch, tmp_path) -> None:
    """Entrée requires_role=['admin'] filtrée pour devuser (rôle 'numerician')."""
    # On écrit un YAML temporaire avec une entrée admin-only.
    fake_yaml = tmp_path / "catalog.yaml"
    fake_yaml.write_text(
        yaml.safe_dump(
            {
                "options": {},
                "catalog": [
                    {
                        "id": "admin.dangerous",
                        "kind": "chat_tool",
                        "category": "admin",
                        "display_name": "Dangereux",
                        "default_enabled": False,
                        "requires_role": ["admin"],
                        "module": "materials_tools.optimade_tools",
                        "functions": [{"name": "fetch_optimade_provider_info"}],
                    },
                    {
                        "id": "open.simple",
                        "kind": "chat_tool",
                        "category": "test",
                        "display_name": "Ouvert",
                        "default_enabled": True,
                        "requires_role": None,
                        "module": "materials_tools.optimade_tools",
                        "functions": [{"name": "fetch_optimade_provider_info"}],
                    },
                ],
            }
        )
    )
    monkeypatch.setattr(tools_module, "_CONFIG_PATH", fake_yaml)

    client = _client()
    resp = client.get("/tools/catalog", headers=_auth_header(client))
    ids = [e["id"] for e in resp.json()["entries"]]
    assert "open.simple" in ids
    assert "admin.dangerous" not in ids  # filtré par role


# ── /me/tools (GET / PUT) ───────────────────────────────────────────────

def test_my_tools_empty_returns_validated_empty() -> None:
    client = _client()
    resp = client.get("/me/tools", headers=_auth_header(client))
    assert resp.status_code == 200
    body = resp.json()
    assert body["prefs"]["enabled"] == {}
    assert body["api_keys_status"] == {}


def test_put_my_tools_persists_and_audits(tmp_path) -> None:
    client = _client()
    headers = _auth_header(client)

    payload = {
        "enabled": {
            "materials.optimade": {
                "module": True,
                "functions": ["fetch_optimade_structures"],
                "options": {},
            }
        }
    }
    resp = client.put("/me/tools", headers=headers, json=payload)
    assert resp.status_code == 200, resp.text
    assert "materials.optimade" in resp.json()["prefs"]["enabled"]

    # Fichier prefs sur disque
    prefs_file = tmp_path / "preferences" / "devuser" / "tools.json"
    assert prefs_file.exists()
    saved = json.loads(prefs_file.read_text())
    assert saved["enabled"]["materials.optimade"]["functions"] == ["fetch_optimade_structures"]

    # Audit log a une entrée enable
    audit_log = tmp_path / "audit" / "devuser" / "tools.log"
    assert audit_log.exists()
    events = [json.loads(line) for line in audit_log.read_text().splitlines() if line]
    assert any(e["action"] == "tools.enable" and e.get("tool_id") == "materials.optimade" for e in events)


def test_put_my_tools_rejects_role_gated(monkeypatch, tmp_path) -> None:
    """Tentative d'activer un outil hors role → 403."""
    fake_yaml = tmp_path / "catalog.yaml"
    fake_yaml.write_text(
        yaml.safe_dump(
            {
                "options": {},
                "catalog": [
                    {
                        "id": "admin.dangerous",
                        "kind": "chat_tool",
                        "category": "admin",
                        "display_name": "Dangereux",
                        "default_enabled": False,
                        "requires_role": ["admin"],
                        "module": "materials_tools.optimade_tools",
                        "functions": [{"name": "fetch_optimade_provider_info"}],
                    }
                ],
            }
        )
    )
    monkeypatch.setattr(tools_module, "_CONFIG_PATH", fake_yaml)

    client = _client()
    resp = client.put(
        "/me/tools",
        headers=_auth_header(client),
        json={"enabled": {"admin.dangerous": {"module": True, "functions": None, "options": {}}}},
    )
    assert resp.status_code == 403


def test_put_my_tools_filters_unknown_ids_silently_on_get(monkeypatch, tmp_path) -> None:
    """Si admin retire un outil, les prefs précédentes doivent être filtrées au GET."""
    client = _client()
    headers = _auth_header(client)

    # 1. User active OPTIMADE (visible dans catalogue actuel).
    client.put("/me/tools", headers=headers, json={
        "enabled": {"materials.optimade": {"module": True, "functions": None, "options": {}}}
    })

    # 2. Admin "retire" OPTIMADE en remplaçant le YAML.
    fake_yaml = tmp_path / "catalog_reduced.yaml"
    fake_yaml.write_text(yaml.safe_dump({"options": {}, "catalog": []}))
    monkeypatch.setattr(tools_module, "_CONFIG_PATH", fake_yaml)

    # 3. GET /me/tools → silencieux, prefs filtrées, warning présent.
    resp = client.get("/me/tools", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "materials.optimade" not in body["prefs"]["enabled"]
    assert any("materials.optimade" in w for w in body["warnings"])


# ── API keys (PUT / DELETE) ─────────────────────────────────────────────

def test_set_and_delete_api_key_chmod_0600(tmp_path) -> None:
    client = _client()
    headers = _auth_header(client)

    # SET
    resp = client.put(
        "/me/tools/materials.optimade/api-key",
        headers=headers,
        json={"env_name": "MP_API_KEY", "value": "super-secret-123"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["value_set"] is True

    # File present, chmod 0600 (skip si filesystem ne supporte pas)
    secrets_file = tmp_path / "secrets" / "devuser" / "api_keys.json"
    assert secrets_file.exists()
    mode = stat.S_IMODE(secrets_file.stat().st_mode)
    if os.name == "posix":
        assert mode == 0o600, f"Expected 0o600 got {oct(mode)}"

    # GET /me/tools : valeur jamais re-servie en clair → seulement le statut.
    resp = client.get("/me/tools", headers=headers)
    body = resp.json()
    assert body["api_keys_status"] == {"materials.optimade": {"MP_API_KEY": True}}
    raw = json.dumps(body)
    assert "super-secret-123" not in raw  # garantit absence dans la réponse

    # Mais la valeur est bien stockée sur disque (lisible côté backend uniquement).
    saved = json.loads(secrets_file.read_text())
    assert saved["by_tool_id"]["materials.optimade"]["MP_API_KEY"] == "super-secret-123"

    # DELETE
    resp = client.delete(
        "/me/tools/materials.optimade/api-key/MP_API_KEY", headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["value_set"] is False


def test_set_api_key_rejects_unknown_tool_id() -> None:
    client = _client()
    resp = client.put(
        "/me/tools/does.not.exist/api-key",
        headers=_auth_header(client),
        json={"env_name": "X", "value": "y"},
    )
    assert resp.status_code == 404


# ── Filtrage chat selon prefs user (validation pratique) ────────────────
# Test plus intégré : on vérifie que /chat/stream avec un toolset stubé
# respecte les prefs user (en l'occurrence, fonctionne même quand l'user
# n'a aucun outil activé — pas de tools= passé à OpenAI).

class _NoToolsCompletions:
    """Stream OpenAI minimal qui ne fait jamais de tool-call : un seul chunk texte."""

    async def create(self, model, messages, stream=False, tools=None, **kwargs):
        # Vérifie qu'on respecte bien le filtrage : si l'user n'a rien activé,
        # tools doit être absent ou liste vide.
        if not stream:
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
                usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
            )

        captured_tools = tools

        async def _iter():
            # Yield un chunk unique pour finir vite, sans tool-call.
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="hi"), index=0, finish_reason=None)]
            )
            yield SimpleNamespace(
                choices=[],
                usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
            )

        # On stocke les tools reçus pour assertion dans le test.
        _NoToolsCompletions.last_tools = captured_tools
        return _iter()


_NoToolsCompletions.last_tools = None


def _server_config():
    from platform_backend.core.server_config import (
        ChatConfig,
        ServerConfig,
        SlapsciServerConfig,
    )

    return ServerConfig(
        slapsci_server=SlapsciServerConfig(
            base_url="http://localhost:8001/v1", api_key="k", model="m"
        ),
        chat=ChatConfig(system_prompt="p"),
    )


def test_default_prefs_put_the_catalogue_defaults_in_the_agent_config(tmp_path) -> None:
    """Without user prefs, the catalogue's own default_enabled decides.

    This used to assert on the ``tools=[...]`` handed to OpenAI. The backend no
    longer builds that call — agent-slapsci does, from a generated config — so
    the same question is now put to the config: which functions end up in it.
    """
    from platform_backend.conversation import agent_session
    from platform_backend.stores import prefs as user_prefs
    from platform_backend.packs.tools import load_catalog

    catalog = load_catalog()
    selections = user_prefs.effective_selections_for_user(
        tmp_path / "prefs", "devuser", catalog
    )
    generated = agent_session.build_agent_config(
        catalog, selections, _server_config(),
        workdir=tmp_path / "ws", config_dir=tmp_path / "cfg",
    )
    assert "fetch_optimade_structures" in generated.enabled_tools


def test_disabling_an_entry_removes_its_functions(tmp_path) -> None:
    from platform_backend.conversation import agent_session
    from platform_backend.packs.tools import UserSelection, load_catalog

    generated = agent_session.build_agent_config(
        load_catalog(),
        {"materials.optimade": UserSelection(enabled=False)},
        _server_config(),
        workdir=tmp_path / "ws", config_dir=tmp_path / "cfg",
    )
    assert "fetch_optimade_structures" not in generated.enabled_tools
