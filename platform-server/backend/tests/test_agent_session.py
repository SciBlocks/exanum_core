"""The bridge between agent-slapsci's session layer and this platform's SSE.

Two things are pinned down here, and neither needs an LLM:

* the head agent is composed from its pack, the user's catalogue and the host;
* an event reaches the browser unchanged.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import yaml
from agent_slapsci.service import protocol as p

from platform_backend.conversation import agent_session
from platform_backend.core.server_config import ChatConfig, ServerConfig, SlapsciServerConfig
from platform_backend.packs.tools import Catalog, CatalogEntry, FunctionEntry, UserSelection

from . import _fake_agent as fake

REPO_PACKS = Path(__file__).resolve().parents[3] / "packs"
REPO_SYSTEM_PACKS = Path(__file__).resolve().parents[3] / "system_packs"


def _cfg() -> ServerConfig:
    return ServerConfig(
        slapsci_server=SlapsciServerConfig(
            base_url="http://localhost:8001/v1", api_key="k", model="anthropic/test-model"
        ),
        chat=ChatConfig(system_prompt="You are a test.", max_history_messages=20),
    )


def _entry_agent(config: dict) -> dict:
    """The composed config is a POOL — of one, so that use_pack can attach to it.

    An Agent has no attach_agent() and no list_agents(); a single-agent config
    made both pack tools fail with "'Agent' object has no attribute
    'list_agents'". This assertion is what keeps that from coming back.
    """
    assert "agents" in config and "pool" in config, "the head agent must be a pool"
    name = config["pool"].get("entry_agent") or next(iter(config["agents"]))
    return config["agents"][name]


def _native(config: dict) -> list:
    return (_entry_agent(config).get("tools") or {}).get("native") or []


def _options(config: dict) -> dict:
    return (_entry_agent(config).get("tools") or {}).get("options") or {}


def _compose(selections, tmp_path, packs_root=None, system_packs_root=None):
    generated = agent_session.build_agent_config(
        _catalog(), selections, _cfg(),
        workdir=tmp_path / "ws", config_dir=tmp_path / "cfg", packs_root=packs_root,
        system_packs_root=system_packs_root,
    )
    return generated, yaml.safe_load(generated.path.read_text())


def _catalog() -> Catalog:
    return Catalog(
        entries=[
            CatalogEntry(
                id="materials.optimade",
                kind="chat_tool",
                category="materials",
                display_name="OPTIMADE",
                module="materials_tools.optimade_tools",
                functions=[
                    FunctionEntry(name="fetch_optimade_structures", default_enabled=True),
                    FunctionEntry(name="fetch_optimade_provider_info", default_enabled=False),
                ],
            ),
            CatalogEntry(
                id="memory.hpc",
                kind="memory",
                category="ecosystem",
                display_name="HPC memory",
                module="memory_tools.always_on_memory",
                expose_as="query_hpc_centers",
                functions=[FunctionEntry(name="query_memory", default_enabled=True)],
            ),
            CatalogEntry(
                id="apptainer.qe",
                kind="apptainer",
                category="compute",
                display_name="QE image",
            ),
        ],
        options={"max_tool_iterations": 9},
    )


# ---------------------------------------------------------------------------
# Composing the head agent
# ---------------------------------------------------------------------------


def test_defaults_put_the_default_enabled_functions_in_the_config(tmp_path) -> None:
    generated, config = _compose(
        {"materials.optimade": UserSelection(enabled=True)}, tmp_path
    )
    functions = {f for entry in _native(config) for f in entry["functions"]}
    assert "fetch_optimade_structures" in functions        # default_enabled
    assert "fetch_optimade_provider_info" not in functions  # not by default
    assert _options(config)["max_tool_iterations"] == 9


def test_an_explicit_function_list_wins_over_the_defaults(tmp_path) -> None:
    generated, _ = _compose(
        {"materials.optimade": UserSelection(
            enabled=True, enabled_functions=["fetch_optimade_provider_info"]
        )},
        tmp_path,
    )
    assert generated.enabled_tools == ["fetch_optimade_provider_info"]


def test_a_disabled_entry_contributes_nothing(tmp_path) -> None:
    generated, _ = _compose({"materials.optimade": UserSelection(enabled=False)}, tmp_path)
    assert generated.enabled_tools == []


def test_an_aliased_entry_is_skipped_out_loud(tmp_path) -> None:
    """A native block cannot rename a function; saying so beats dropping it."""
    generated, _ = _compose({"memory.hpc": UserSelection(enabled=True)}, tmp_path)
    assert generated.enabled_tools == []
    skipped = {s["id"]: s["reason"] for s in generated.skipped}
    assert "memory.hpc" in skipped
    assert "query_hpc_centers" in skipped["memory.hpc"]


def test_an_apptainer_entry_is_not_a_tool(tmp_path) -> None:
    generated, _ = _compose({"apptainer.qe": UserSelection(enabled=True)}, tmp_path)
    assert generated.enabled_tools == []
    assert "apptainer.qe" not in {s["id"] for s in generated.skipped}


def test_without_the_head_pack_it_degrades_and_says_so(tmp_path) -> None:
    generated, config = _compose({}, tmp_path, packs_root=tmp_path / "nothing-here")
    assert any("conversation" in s["id"] for s in generated.skipped)
    assert "use_pack" not in generated.enabled_tools
    assert _entry_agent(config)["system_prompt"]      # still usable


def test_the_head_pack_supplies_the_prompt_and_the_pack_tools(tmp_path) -> None:
    generated, config = _compose({}, tmp_path, packs_root=REPO_PACKS, system_packs_root=REPO_SYSTEM_PACKS)
    agent = _entry_agent(config)

    # From the pack, not invented here.
    assert agent["prompt_file"].endswith("prompts/head.md")
    assert Path(agent["prompt_file"]).exists(), "{here} must be resolved against the pack"
    assert {"list_packs", "use_pack", "delegate"} <= set(generated.enabled_tools)

    entry = next(e for e in _native(config) if e["module"] == "pack_kit.tools")
    # Per-session paths travel with the pool, never through os.environ, which
    # agent-slapsci would write for good and every other user would then read.
    assert not any(k.startswith("PACK_KIT_") for k in entry.get("env", {}))
    settings = generated.pack_settings
    # The workspace is what lets a pack hand a file to another one.
    assert settings.workspace == tmp_path / "ws"
    assert settings.packs_root == REPO_PACKS


def test_the_head_pack_is_read_from_the_system_packs_not_the_packs_root(tmp_path) -> None:
    """A directory a user named `conversation` in packs/ must not become the head."""
    impostor = tmp_path / "packs" / "conversation"
    (impostor / "prompts").mkdir(parents=True)
    (impostor / "config.yaml").write_text("agents: {head: {system_prompt: impostor}}\n")

    _, config = _compose({}, tmp_path, packs_root=tmp_path / "packs",
                         system_packs_root=REPO_SYSTEM_PACKS)

    assert _entry_agent(config)["prompt_file"].startswith(str(REPO_SYSTEM_PACKS))


def test_the_host_gives_the_head_agent_its_read_of_the_target(tmp_path) -> None:
    """hpc_check_machine comes from remote_execution's module, wired by the host."""
    _, config = _compose({}, tmp_path, packs_root=REPO_PACKS, system_packs_root=REPO_SYSTEM_PACKS)

    hpc = [e for e in _native(config) if str(e.get("file", "")).endswith("hpc_remote.py")]
    assert [e["functions"] for e in hpc] == [["hpc_check_machine"]]


def test_the_deployment_decides_which_llm_serves_the_head_agent(tmp_path) -> None:
    """Same rule as every pack: the host decides, the pack's value is a default."""
    _, config = _compose({}, tmp_path, packs_root=REPO_PACKS, system_packs_root=REPO_SYSTEM_PACKS)
    agent = _entry_agent(config)
    assert (agent["provider"], agent["model"]) == ("anthropic", "test-model")


def test_the_workspace_replaces_the_packs_own_sandbox(tmp_path) -> None:
    _, config = _compose({}, tmp_path, packs_root=REPO_PACKS, system_packs_root=REPO_SYSTEM_PACKS)
    assert _options(config)["workdir"] == str(tmp_path / "ws")


def test_provider_and_model_reads_the_provider_slash_model_form() -> None:
    assert agent_session.provider_and_model(_cfg()) == ("anthropic", "test-model")


def test_a_bare_model_name_still_routes_through_the_openai_endpoint(tmp_path) -> None:
    cfg = _cfg()
    cfg.slapsci_server.model = "some-model"
    assert agent_session.provider_and_model(cfg) == ("openai", "some-model")


# ---------------------------------------------------------------------------
# Events reach the browser unchanged
# ---------------------------------------------------------------------------


def test_wire_passes_the_native_event_through() -> None:
    """No renaming: agent-slapsci's own renderer switches on the native names.

    Translating them would mean forking a shared asset to un-translate it, and
    would drop what nothing else recovers — thinking, approvals, choices, and the
    `agent` field that renders a delegation as its own thread.
    """
    payload = agent_session.wire(fake.text("hello"))
    assert payload["type"] == "assistant_text" and payload["text"] == "hello"

    payload = agent_session.wire(fake.tool_call("c1", "search", q="x"))
    assert payload["type"] == "tool_call"
    assert payload["tool_call"]["name"] == "search"
    assert payload["tool_call"]["args"] == {"q": "x"}

    payload = agent_session.wire(fake.tool_result("c1", "search", "ok", duration_ms=7))
    assert payload["type"] == "tool_result"
    assert payload["tool_result"]["ok"] is True

    assert agent_session.wire(fake.error("boom"))["error"] == "boom"


def test_wire_keeps_the_turn_boundaries() -> None:
    """The renderer opens and closes a turn on these; dropping them strands it."""
    assert agent_session.wire(fake.turn_ended())["type"] == "turn_ended"
    started = p.Event(type=p.EventType.TURN_STARTED)
    assert agent_session.wire(started)["type"] == "turn_started"


def test_wire_is_json_serialisable() -> None:
    """It goes straight onto an SSE frame, so it must survive json.dumps."""
    json.dumps(agent_session.wire(fake.tool_result("c1", "n", "r")))


@pytest.mark.asyncio
async def test_stream_turn_produces_the_expected_sse_and_provenance() -> None:
    controller = fake.FakeController(fake.scripted_tool_turn())
    seen: dict = {}

    def on_finished(reply, calls, usage):
        seen["reply"] = reply
        seen["calls"] = calls
        seen["usage"] = usage
        return "run-42"

    chunks = [
        c async for c in agent_session.stream_turn(
            controller, "cherche BaTiO3", meta={"session_id": "s1"},
            on_finished=on_finished,
        )
    ]
    events = [json.loads(c.decode()[len("data: "):]) for c in chunks]
    kinds = [e["type"] for e in events]

    assert kinds[0] == "meta" and kinds[-1] == "done"
    assert "tool_call" in kinds and "tool_result" in kinds
    assert events[-1]["run_id"] == "run-42"

    call = next(e for e in events if e["type"] == "tool_call")["tool_call"]
    assert call["name"] == "fake_search"
    assert call["args"] == {"formula": "BaTiO3", "limit": 2}

    # The turn's own reply wins over the concatenated fragments.
    assert seen["reply"] == "Trouvé 2 structures."
    assert [c["name"] for c in seen["calls"]] == ["fake_search"]
    assert seen["calls"][0]["ok"] is True

    assert controller.sent == ["cherche BaTiO3"]
    assert controller.subscription.closed, "the subscription must be released"


@pytest.mark.asyncio
async def test_a_failed_tool_is_reported_as_failed() -> None:
    controller = fake.FakeController([
        fake.tool_call("c1", "boom"),
        fake.tool_result("c1", "boom", "kaboom", ok=False),
        fake.turn_ended("sorry"),
    ])
    captured: dict = {}

    def on_finished(reply, calls, usage):
        captured["calls"] = calls
        return "run-1"

    chunks = [
        c async for c in agent_session.stream_turn(
            controller, "go", meta={}, on_finished=on_finished
        )
    ]
    events = [json.loads(c.decode()[len("data: "):]) for c in chunks]
    result = next(e for e in events if e["type"] == "tool_result")["tool_result"]
    assert result["ok"] is False
    assert "kaboom" in result["result"]
    assert captured["calls"][0]["ok"] is False


# ---------------------------------------------------------------------------
# Token accounting
# ---------------------------------------------------------------------------
#
# The counts come from agent-slapsci's USAGE events, one per model round trip.
# This side does two things with them: pass them through to the client, which
# draws the counter, and hand them to provenance, which is where a footprint
# gets computed from later.


@pytest.mark.asyncio
async def test_the_counter_reaches_the_client_untranslated() -> None:
    """Same rule as every other event: the renderer switches on native names."""
    controller = fake.FakeController(fake.scripted_tool_turn())
    chunks = [
        c async for c in agent_session.stream_turn(
            controller, "go", meta={}, on_finished=lambda *a: "run-1"
        )
    ]
    events = [json.loads(c.decode()[len("data: "):]) for c in chunks]

    counters = [e["usage"] for e in events if e["type"] == "usage"]
    assert len(counters) == 2
    assert counters[0]["input_tokens"] == 1200
    # The running total is on the event, so a client that connected late — or
    # one that keeps no state — renders a correct counter from any single one.
    assert counters[-1]["session_total_tokens"] == 2700


@pytest.mark.asyncio
async def test_provenance_receives_one_entry_per_model_round_trip() -> None:
    """Not summed here: each carries the model that produced it, and a turn can
    involve more than one once a delegation is in play."""
    controller = fake.FakeController(fake.scripted_tool_turn())
    seen: dict = {}

    def on_finished(reply, calls, usage):
        seen["usage"] = usage
        return "run-1"

    async for _ in agent_session.stream_turn(
        controller, "go", meta={}, on_finished=on_finished
    ):
        pass

    assert [u["input_tokens"] for u in seen["usage"]] == [1200, 1400]
    assert all(u["model"] == "anthropic/claude-sonnet-4-6" for u in seen["usage"])


@pytest.mark.asyncio
async def test_a_turn_with_no_usage_reports_none_rather_than_zero() -> None:
    """Several providers report no usage at all. A record claiming 0 tokens is
    a wrong measurement where an absent one is an honest gap."""
    controller = fake.FakeController([
        fake.text("bonjour"),
        fake.turn_ended("bonjour"),
    ])
    seen: dict = {}

    def on_finished(reply, calls, usage):
        seen["usage"] = usage
        return "run-1"

    async for _ in agent_session.stream_turn(
        controller, "go", meta={}, on_finished=on_finished
    ):
        pass

    assert seen["usage"] == []


def test_the_head_agent_reads_what_can_run_and_submits_nothing(tmp_path) -> None:
    """run_applications only: submitting belongs to the packs that declare it."""
    _, config = _compose({}, tmp_path, packs_root=REPO_PACKS, system_packs_root=REPO_SYSTEM_PACKS)

    run = [e for e in _native(config) if e.get("module") == "execution_kit.tools"]
    assert [e["functions"] for e in run] == [["run_applications"]]


def test_the_user_switches_reach_the_pack_tools_through_the_session(tmp_path) -> None:
    generated = agent_session.build_agent_config(
        _catalog(), {}, _cfg(),
        workdir=tmp_path / "ws", config_dir=tmp_path / "cfg",
        packs_root=REPO_PACKS, system_packs_root=REPO_SYSTEM_PACKS,
        disabled_packs=["diamond_catalog"], may_build_packs=True,
    )
    assert generated.pack_settings.disabled == frozenset({"diamond_catalog"})
    assert generated.pack_settings.may_build is True


@pytest.mark.asyncio
async def test_a_turn_binds_its_own_session_settings(tmp_path, monkeypatch) -> None:
    """What a pack tool reads during a turn is that session's, not os.environ's."""
    from pack_kit import SessionSettings, current_settings

    seen = {}

    class Controller:
        runner = object()

        def subscribe(self):
            class Subscription:
                def __aiter__(self):
                    return self

                async def __anext__(self):
                    raise StopAsyncIteration

                def close(self):
                    pass
            return Subscription()

        async def send(self, message):
            async def turn():
                seen["settings"] = current_settings()
            await asyncio.create_task(turn())

    monkeypatch.setenv("PACK_KIT_PACKS_ROOT", "/someone/else")
    mine = SessionSettings(packs_root=tmp_path / "packs", workspace=tmp_path / "ws")
    stream = agent_session.stream_turn(Controller(), "hi", meta={}, on_finished=lambda *a: None,
                                       pack_settings=mine)
    async for _ in stream:
        pass
    assert seen["settings"] is mine
