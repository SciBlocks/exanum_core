"""Which LLM serves a pack.

A pack ships machinery, not a model. Three sources can supply one, and they are
ranked:

1. **The user's own choice** — their local ollama, their llama.cpp, their
   slapsci-server, or a commercial provider they pay for.
2. **What the pack's publisher offers**, when it offers one at all.
3. **What the pack's config happens to say** — the publisher's own development
   endpoint, which is a default and not an intent.

The user comes first, deliberately. Two reasons, and neither is a preference:

- **Sovereignty.** Using a pack's LLM means the prompts — structures,
  parameters, results — leave for its publisher's service. That cannot happen by
  default without being said.
- **Reproducibility.** The model that produced a result belongs in its
  provenance. If it changes because a pack was updated, the result stops being
  comparable, and nothing signals it.

So a publisher's LLM fills a gap; it never overrides a choice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Keys agent-slapsci understands as endpoint overrides.
_OVERRIDE_KEYS = ("provider", "model", "api_key", "api_url")


@dataclass
class LLMChoice:
    """What to pass to ``attach_agent``, and where it came from."""

    overrides: dict[str, Any] = field(default_factory=dict)
    source: str = "pack_default"
    note: str = ""

    def as_kwargs(self) -> dict[str, Any]:
        return dict(self.overrides)


def resolve(
    user_preference: dict[str, Any] | None,
    pack_offer: dict[str, Any] | None,
    *,
    accept_pack_llm: bool = True,
) -> LLMChoice:
    """Decide which LLM serves a pack.

    Args:
        user_preference: What the user pinned, e.g.
            ``{"provider": "ollama", "api_url": "http://localhost:11434"}``.
            Empty or None means they pinned nothing.
        pack_offer: The manifest's ``provides_llm`` block, if any.
        accept_pack_llm: Whether a publisher-supplied LLM may be used at all.
            False keeps every prompt inside the user's own perimeter, at the cost
            of falling back to the pack config's default endpoint.

    Returns:
        An :class:`LLMChoice`. Its ``note`` is meant to be shown, not logged: a
        substitution nobody sees is a substitution nobody can question.
    """
    user_preference = {
        k: v for k, v in (user_preference or {}).items()
        if k in _OVERRIDE_KEYS and v
    }
    pack_offer = {
        k: v for k, v in (pack_offer or {}).items()
        if k in _OVERRIDE_KEYS and v
    }

    if user_preference:
        return LLMChoice(
            overrides=user_preference,
            source="user",
            note=_describe("Serving this pack with your own LLM", user_preference),
        )

    if pack_offer and accept_pack_llm:
        return LLMChoice(
            overrides=pack_offer,
            source="pack_offer",
            note=(
                _describe("This pack's publisher supplies an LLM", pack_offer)
                + " — your prompts will reach their service. Pin your own to avoid it."
            ),
        )

    if pack_offer and not accept_pack_llm:
        return LLMChoice(
            overrides={},
            source="pack_default",
            note=(
                "This pack's publisher supplies an LLM, which was declined by "
                "policy. Falling back to the endpoint written in its config."
            ),
        )

    return LLMChoice(
        overrides={},
        source="pack_default",
        note="No LLM pinned and none supplied: using what the pack config declares.",
    )


def _describe(prefix: str, overrides: dict[str, Any]) -> str:
    shown = ", ".join(
        f"{k}={v}" for k, v in overrides.items() if k != "api_key"
    )
    return f"{prefix} ({shown})." if shown else f"{prefix}."
