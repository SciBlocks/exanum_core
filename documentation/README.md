# ExaNum — documentation

**ExaNum** is an agentic platform for computational materials science. A head
agent talks to the user and connects **packs** — specialist agents that each know
one code, one infrastructure, one job — as the conversation needs them. What the
work produces is captured as **methods** (the procedure, generalised and
human-validated) and **capsules** (the run, frozen and replayable).

This directory describes **what is actually built**, read from the code, and what
is designed and still owed. It is written to be usable as presentation material.

> **On the `thin-server` branch** the Terminal page, JupyterLab, docker-ctrl,
> gateway-node and the containers they started are **removed** (2026-12-16,
> `documentation/security/remaining-work.md`). Passages below describing them
> describe `main`, the single-user platform, which keeps them.

> The single working design document is [`../Architecture.md`](../Architecture.md).
> It is longer, argumentative, and records decisions with their reasons. These
> files are the readable projection of it, plus a factual audit of the source
> tree as it stands.

---

## Reading order

| # | file | what it answers | audience |
|---|---|---|---|
| 1 | [`01-philosophy.md`](01-philosophy.md) | Why this exists, what problem it attacks, what it refuses to be | everyone — start here |
| 2 | [`02-architecture.md`](02-architecture.md) | Which processes run, who calls whom, how a turn happens | architects, integrators |
| 3 | [`03-packs.md`](03-packs.md) | What a pack is, system packs vs. added packs, how one is built | pack maintainers |
| 4 | [`04-methods-and-capsules.md`](04-methods-and-capsules.md) | How knowledge is capitalised: method, capsule, instantiation | scientists, methodologists |
| 5 | [`05-execution-and-provenance.md`](05-execution-and-provenance.md) | Where calculations run, and what is recorded about them | HPC, reproducibility |
| 6 | [`06-user-interface.md`](06-user-interface.md) | The screens, the gestures, and what each one commits to | UX, demo preparation |
| 7 | [`07-interfaces.md`](07-interfaces.md) | HTTP surface, event stream, configuration, stores | developers |
| 8 | [`08-roadmap.md`](08-roadmap.md) | What is built, what is owed, what was rejected — **including the shared results memory** | steering |

Design notes — proposals under discussion, written before the code they describe:

- [`design/execution-on-haps.md`](design/execution-on-haps.md) — running calculations through published HAPS applications instead of agent-written scripts; the execution library that owns the four verbs

---

## The three-minute version

```mermaid
flowchart TB
    U["User"] -->|question| H["Head agent<br/>system_packs/conversation"]
    H -->|"use_pack"| P1["quantum_espresso<br/>knows the code"]
    H -->|"use_pack"| P2["hpc_infrastructure<br/>knows the machines"]
    H -->|"use_pack"| P3["remote_execution<br/>runs the job"]
    H -->|"find_method"| M["Method library<br/>validated procedures"]
    P3 --> C["Container<br/>docker or apptainer"]
    C --> R["Results in /workspace"]
    R --> PR["Provenance + object store"]
    PR --> CAP["Capsule — frozen, replayable"]
    CAP --> M
    M -.->|"read before planning"| H

    classDef agent fill:#1f6feb22,stroke:#1f6feb
    classDef store fill:#8957e522,stroke:#8957e5
    class H,P1,P2,P3 agent
    class M,PR,CAP store
```

Four claims hold the design together:

1. **Expertise is packaged, not prompted.** A pack ships an ontological memory
   built from the code's own documentation — not a paragraph of system prompt.
2. **The agent layer never talks to a scheduler.** It talks to four verbs:
   `submit`, `poll`, `fetch`, `cancel`. The transport underneath will be replaced;
   nothing above it moves.
3. **A method freezes the decisions and their owners; a script freezes the
   numbers.** That distinction is the whole method format.
4. **A result you cannot trace is a result you cannot defend.** Every turn writes
   a provenance record; every byte it names is kept; a frozen run replays with an
   empty `$HOME` and is compared on its results, never on its exit code.

---

## Language

Per [`../CLAUDE.md`](../CLAUDE.md), everything produced in this repository is in
English — code, ontologies, prompts, configs and documents alike. The one
exception is conversation with the user.

**A French translation for presentation lives in [`fr/`](fr/README.md).** It is a
projection, not a second source of truth: when the two disagree, this version is
the one to trust, and the French one is the one to fix.

## Status of this document

Written against the working tree at the time of writing:
**387 tests passing here** (`uv run python -m pytest -q`), **73 in `pack-kit`**
since the machinery moved to its own repository, ~421 in `agent-slapsci`,
frontend typecheck clean.
Where something is designed but not built, it says so in the same sentence.
</content>
</invoke>
