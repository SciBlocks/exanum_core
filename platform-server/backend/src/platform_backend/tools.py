"""Agentic tools loader.

Reads tools_config.yaml (format inspired by agent-slapsci), introspects the
declared Python functions via slapsci.utils.tool_manager, and exposes:
  - OpenAI-format tool schemas (to pass as `tools=` to the chat completion)
  - An executable ToolRegistry (async-capable, dispatches sync+async)

The loader is deliberately standalone (no agent-slapsci dependency) to avoid
the slapsci source-conflict in uv resolution. MCP-server tools are not
supported at this stage — only `native:` entries with `module:` or `file:`.
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from slapsci.utils.tool_manager import (
    ToolRegistry,
    convert_to_openai_format,
    create_tool_from_function,
)

log = logging.getLogger(__name__)

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
_CONFIG_PATH = _BACKEND_ROOT / "tools_config.yaml"


class AgenticToolset:
    """Bundle of tool schemas + executable registry + options."""

    def __init__(
        self,
        schemas: list[dict],
        registry: ToolRegistry,
        options: dict,
    ) -> None:
        self.schemas = schemas
        self.registry = registry
        self.options = options

    @property
    def enabled(self) -> bool:
        return bool(self.schemas)

    @property
    def max_iterations(self) -> int:
        return int(self.options.get("max_tool_iterations", 15))

    async def execute(self, name: str, arguments: dict) -> Any:
        return await self.registry.execute(name, arguments)


_toolset: AgenticToolset | None = None


def _to_chat_completions_tool(schema: dict) -> dict:
    """slapsci emits a flat form {type, name, description, parameters}.
    OpenAI chat.completions expects {type, function: {name, description, parameters}}.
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


def _resolve_env(env: dict[str, str], config_path: Path) -> None:
    """Apply per-item env vars with {here} / {workdir} placeholders resolved."""
    here = str(config_path.parent)
    workdir = os.environ.get("CODING_WORKDIR", str(Path.cwd()))
    for key, raw in env.items():
        value = str(raw).replace("{here}", here).replace("{workdir}", workdir)
        os.environ[key] = value


def _load_module_from_file(file_path: Path) -> Any:
    pkg_root = file_path.parent
    while (pkg_root / "__init__.py").exists():
        pkg_root = pkg_root.parent
    if str(pkg_root) not in sys.path:
        sys.path.insert(0, str(pkg_root))
    spec = importlib.util.spec_from_file_location("_tool_module", file_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_config(config_path: Path) -> tuple[list, ToolRegistry, dict]:
    """Parse the native tool entries and build (schemas, registry, options)."""
    with open(config_path) as f:
        raw = yaml.safe_load(f) or {}
    tools_block = raw.get("tools", {}) or {}
    options = tools_block.get("options") or {}

    universal: list = []
    registry = ToolRegistry()

    for item in tools_block.get("native", []) or []:
        if "env" in item and item["env"]:
            _resolve_env(item["env"], config_path)

        raw_module = item.get("module", "")
        if "file" in item or raw_module.startswith("/") or raw_module.endswith(".py"):
            raw_path = item.get("file", raw_module)
            file_path = Path(raw_path.replace("{here}", str(config_path.parent))).resolve()
            module = _load_module_from_file(file_path)
        else:
            module = importlib.import_module(raw_module)

        names = item["functions"] if "functions" in item else [item["function"]]
        for fn_name in names:
            func = getattr(module, fn_name)
            universal.append(create_tool_from_function(func))
            registry.register(func.__name__, func)

    return universal, registry, options


async def load_toolset() -> AgenticToolset:
    """Load the toolset once. Call at app startup (lifespan)."""
    global _toolset
    if _toolset is not None:
        return _toolset

    if not _CONFIG_PATH.exists():
        log.warning(
            "tools_config.yaml not found at %s — agentic chat disabled.",
            _CONFIG_PATH,
        )
        _toolset = AgenticToolset(schemas=[], registry=ToolRegistry(), options={})
        return _toolset

    universal, registry, options = _load_config(_CONFIG_PATH)
    raw_schemas = convert_to_openai_format(universal) if universal else []
    schemas = [_to_chat_completions_tool(t) for t in raw_schemas]
    _toolset = AgenticToolset(schemas=schemas, registry=registry, options=options)
    log.info(
        "Loaded %d agentic tools: %s",
        len(schemas),
        ", ".join(sorted(registry.get_tool_names())),
    )
    return _toolset


def get_toolset() -> AgenticToolset:
    """Return the loaded toolset. Empty toolset if startup didn't load it."""
    if _toolset is None:
        return AgenticToolset(schemas=[], registry=ToolRegistry(), options={})
    return _toolset
