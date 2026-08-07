"""use_pack end to end: a head agent that gains a capability mid-session.

No real LLM calls — the provider is mocked as in agent-slapsci's own pool tests.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from pack_kit import llm_policy, registry
from pack_kit.runtime import NoPoolBound, current_pool, pool_context
from pack_kit.tools import list_packs, use_pack


# ---------------------------------------------------------------------------
# Fixtures: a head config, and a packs root holding one real pack
# ---------------------------------------------------------------------------


@pytest.fixture
def head_config(tmp_path):
    cfg = tmp_path / "head.yaml"
    cfg.write_text(
        """
agents:
  head:
    provider: anthropic
    model: claude-haiku-4-5
    system_prompt: "You are the head agent."
    tools:
      builtin: [files_read]
pool:
  entry_agent: head
  max_depth: 3
"""
    )
    return cfg


@pytest.fixture
def packs_root(tmp_path, monkeypatch):
    root = tmp_path / "packs"
    qe = root / "quantum_espresso"
    (qe / "prompts").mkdir(parents=True)
    (qe / "prompts" / "lead.md").write_text(
        "# Quantum ESPRESSO lead\n\n"
        "Writes and checks pw.x inputs. Call for anything QE.\n\n"
        "Body that is not part of the description.\n"
    )
    # ONE file: the `pack:` block is ignored by agent-slapsci and read by pack-kit.
    (qe / "config.yaml").write_text(
        """
pack:
  version: "0.1.0"
  aliases: [qe, quantum-espresso, pwscf]
  container:
    digest: "sha256:f523a1bb4bb73a6cc5718c18327463a39db005cb0dd2832f303355c0cba5c85a"
    code_version: "7.5"

agents:
  qe_lead:
    provider: anthropic
    model: claude-haiku-4-5
    prompt_file: "{here}/prompts/lead.md"
    tools:
      agents: [qe_scholar]
      builtin: [files_read]
  qe_scholar:
    provider: anthropic
    model: claude-haiku-4-5
    system_prompt: "Reads QE documentation."
    tools:
      builtin: [files_read]
pool:
  entry_agent: qe_lead
  max_depth: 3
"""
    )
    monkeypatch.setenv(registry.DEFAULT_PACKS_ROOT_ENV, str(root))
    return root


def _mock_provider():
    p = MagicMock()
    p.history = MagicMock()
    p.history.add_message = MagicMock()
    p.start_trace = MagicMock()
    p.close = MagicMock()
    return p


async def _head(config):
    from agent_slapsci.pool import AgentPool

    return await AgentPool.from_config(config)


def _tools(agent) -> set[str]:
    return set(agent._registry.get_tool_names())


# ---------------------------------------------------------------------------
# The scenario
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_head_gains_the_capability_mid_session(head_config, packs_root):
    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)

        assert "delegate_to_quantum_espresso" not in _tools(pool.entry_agent)

        with pool_context(pool):
            out = json.loads(await use_pack("quantum_espresso"))

        assert out["status"] == "connected"
        assert out["tool"] == "delegate_to_quantum_espresso"
        assert out["container_digest"].startswith("sha256:f523a1bb")
        # The capability is usable on the very next turn.
        assert "delegate_to_quantum_espresso" in _tools(pool.entry_agent)
    pool.close()


@pytest.mark.asyncio
async def test_alias_resolves(head_config, packs_root):
    """A user says "QE"; the pack directory is quantum_espresso."""
    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)
        with pool_context(pool):
            out = json.loads(await use_pack("Quantum-ESPRESSO"))
    assert out["status"] == "connected"
    pool.close()


@pytest.mark.asyncio
async def test_second_call_is_harmless(head_config, packs_root):
    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)
        with pool_context(pool):
            await use_pack("quantum_espresso")
            again = json.loads(await use_pack("quantum_espresso"))
    assert again["status"] == "already_connected"
    pool.close()


@pytest.mark.asyncio
async def test_unknown_pack_names_what_exists(head_config, packs_root):
    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)
        with pool_context(pool):
            out = json.loads(await use_pack("vasp"))
    assert out["status"] == "not_found"
    assert "quantum_espresso" in out["message"]
    pool.close()


@pytest.mark.asyncio
async def test_broken_pack_leaves_nothing_behind(head_config, packs_root):
    broken = packs_root / "broken"
    broken.mkdir()
    (broken / "config.yaml").write_text(
        """
agents:
  x:
    provider: anthropic
    model: claude-haiku-4-5
    system_prompt: "Broken."
    tools:
      builtin: [no_such_group]
"""
    )
    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)
        with pool_context(pool):
            out = json.loads(await use_pack("broken"))

        assert out["status"] == "attach_failed"
        assert pool.list_agents() == ["head"]
    pool.close()


@pytest.mark.asyncio
async def test_without_pool_context_it_fails_loudly(packs_root):
    out = json.loads(await use_pack("quantum_espresso"))
    assert out["status"] == "error"
    assert "pool_context" in out["reason"]


def test_list_packs_reports_what_is_installed(packs_root):
    out = json.loads(list_packs())
    assert out["count"] == 1
    assert out["packs"][0]["name"] == "quantum_espresso"
    assert out["packs"][0]["connected"] is False


def test_current_pool_outside_context_raises():
    with pytest.raises(NoPoolBound):
        current_pool()


# ---------------------------------------------------------------------------
# Which LLM serves the pack: user first, publisher as a fallback
# ---------------------------------------------------------------------------


def test_user_choice_outranks_a_publisher_offer():
    choice = llm_policy.resolve(
        {"provider": "ollama", "api_url": "http://localhost:11434"},
        {"provider": "openai", "api_url": "https://publisher.example/v1"},
    )
    assert choice.source == "user"
    assert choice.overrides["provider"] == "ollama"


def test_publisher_offer_fills_a_gap():
    choice = llm_policy.resolve(
        None, {"provider": "openai", "api_url": "https://publisher.example/v1"}
    )
    assert choice.source == "pack_offer"
    # The user must be told their prompts leave.
    assert "their service" in choice.note


def test_publisher_offer_can_be_declined():
    choice = llm_policy.resolve(
        None,
        {"provider": "openai", "api_url": "https://publisher.example/v1"},
        accept_pack_llm=False,
    )
    assert choice.source == "pack_default"
    assert choice.overrides == {}


def test_api_key_never_appears_in_the_note():
    choice = llm_policy.resolve({"provider": "openai", "api_key": "sk-secret"}, None)
    assert "sk-secret" not in choice.note


@pytest.mark.asyncio
async def test_user_llm_is_passed_through_to_the_pack(head_config, packs_root, monkeypatch):
    monkeypatch.setenv("PACK_KIT_USER_PROVIDER", "ollama")
    monkeypatch.setenv("PACK_KIT_USER_MODEL", "qwen3:14b")

    seen: list[tuple] = []

    def spy(provider_type, model_name, **kwargs):
        seen.append((provider_type, model_name))
        return _mock_provider()

    with patch("agent_slapsci.agent.get_llm_provider", side_effect=spy):
        pool = await _head(head_config)
        with pool_context(pool):
            out = json.loads(await use_pack("quantum_espresso"))

    assert out["llm_source"] == "user"
    # Both agents of the pack were built with the user's LLM, not the config's.
    assert ("ollama", "qwen3:14b") in seen
    assert ("anthropic", "claude-haiku-4-5") in seen  # the head, built earlier
    pool.close()


# ---------------------------------------------------------------------------
# The real pack in this repository, not a fixture
# ---------------------------------------------------------------------------


def test_the_shipped_qe_pack_is_readable():
    """Guards the single-file format against a drift in packs/quantum_espresso."""
    from pathlib import Path

    repo_packs = Path(__file__).resolve().parents[2] / "packs"
    pack = registry.find_installed("qe", repo_packs)      # by alias, as a user says it

    assert pack is not None, f"quantum_espresso not found under {repo_packs}"
    assert pack.name == "quantum_espresso"
    assert pack.version == "0.1.0"
    # Identity is the digest, never the tag.
    assert pack.container_digest.startswith("sha256:f523a1bb")
    assert pack.container.get("tag") == "latest"
    # The description comes from the entry agent's prompt, not from a duplicate.
    assert "pw.x" in pack.description
    # This publisher supplies no LLM, so the user's choice is what will serve it.
    assert pack.provides_llm == {}


# ── Packs switched off for this user ─────────────────────────────────────
#
# Installed for the deployment, ruled out for a conversation. Hiding a pack from
# list_packs is not enough on its own: a model that saw it earlier in the
# conversation would attach it by name, so use_pack refuses it too.


def test_a_switched_off_pack_is_not_listed(packs_root, monkeypatch):
    monkeypatch.setenv("PACK_KIT_DISABLED_PACKS", "quantum_espresso")

    listed = json.loads(list_packs())
    assert [p["name"] for p in listed["packs"]] == []
    assert listed["count"] == 0


@pytest.mark.asyncio
async def test_use_pack_refuses_a_switched_off_pack(head_config, packs_root, monkeypatch):
    monkeypatch.setenv("PACK_KIT_DISABLED_PACKS", "quantum_espresso")

    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)
        with pool_context(pool):
            result = json.loads(await use_pack("quantum_espresso"))

        assert result["status"] == "disabled"
        assert "switched off" in result["message"]
        assert "delegate_to_quantum_espresso" not in _tools(pool.entry_agent)
    pool.close()


@pytest.mark.asyncio
async def test_an_alias_does_not_get_round_a_switched_off_pack(head_config, packs_root, monkeypatch):
    """The check is on the RESOLVED pack, not on the name asked for: a pack
    switched off under its own name would otherwise come back as "qe"."""
    monkeypatch.setenv("PACK_KIT_DISABLED_PACKS", "quantum_espresso")

    with patch("agent_slapsci.agent.get_llm_provider", return_value=_mock_provider()):
        pool = await _head(head_config)
        with pool_context(pool):
            result = json.loads(await use_pack("qe"))

        assert result["status"] == "disabled"
    pool.close()


def test_leaving_the_switch_alone_changes_nothing(packs_root, monkeypatch):
    monkeypatch.delenv("PACK_KIT_DISABLED_PACKS", raising=False)

    listed = json.loads(list_packs())
    assert [p["name"] for p in listed["packs"]] == ["quantum_espresso"]


# ── Building a pack around a container, from the conversation ────────────
#
# The same gesture the `+` button performs, offered to the head agent. The rule
# on who may is decided by the HOST and injected: a tool that writes into a
# shared packs directory must not be governed from inside the conversation that
# calls it.

def test_building_a_pack_is_refused_unless_the_host_allowed_it(packs_root, monkeypatch):
    from pack_kit.tools import add_pack_for_container

    monkeypatch.delenv("PACK_KIT_MAY_BUILD_PACKS", raising=False)

    result = json.loads(add_pack_for_container("oras://reg.org/p/lammps.sif:latest"))
    assert result["status"] == "not_allowed"
    assert not (packs_root / "lammps").exists()


def test_a_pack_is_built_around_an_image(packs_root, monkeypatch):
    from pack_kit.tools import add_pack_for_container

    monkeypatch.setenv("PACK_KIT_MAY_BUILD_PACKS", "true")

    result = json.loads(
        add_pack_for_container("oras://reg.org/p/lammps.sif:latest", label="LAMMPS")
    )
    assert result["status"] == "created"
    assert result["pack"] == "lammps"
    # What it can and cannot do is part of the answer, not a detail to discover.
    assert "memory is empty" in result["next"]
    assert (packs_root / "lammps" / "config.yaml").exists()


def test_it_refuses_to_wrap_an_image_a_pack_already_wraps(packs_root, monkeypatch):
    """The fixture's pack declares no registry, so wrap one first and retry."""
    from pack_kit.tools import add_pack_for_container

    monkeypatch.setenv("PACK_KIT_MAY_BUILD_PACKS", "true")
    json.loads(add_pack_for_container("oras://reg.org/p/xtb.sif:latest"))

    again = json.loads(
        add_pack_for_container("oras://reg.org/p/xtb.sif:latest", name="xtb_again")
    )
    assert again["status"] == "already_wrapped"
    assert again["pack"] == "xtb"
    assert not (packs_root / "xtb_again").exists()
