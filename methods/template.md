---
# THE TEMPLATE. Copy it, do not edit it in place.
#
#   python -m methods <your-copy>.md
#
# It validates with two warnings and no errors, which is the state the capture
# gesture leaves a draft in: well-formed, and not yet anybody's method. The
# warnings name what a human still has to do.
#
# Add `--packs-root packs` once `requires:` names real packs. Until then that
# check correctly refuses it: a template names no pack anybody has installed,
# and a template that named real ones would not be a template — it would be one
# code's method with the numbers taken out.
#
# Everything in angle brackets is a placeholder and must be replaced. Nothing
# here is domain-specific on purpose: a template carrying one code's parameters
# gets copied for another code and keeps them, which is how a library fills with
# files nobody can read. The comments illustrate with a plane-wave DFT case
# because it is the one this repository measured — the illustrations are prose,
# never structure to copy.

id: owner/what-this-computes
version: 0.1.0
title: <one line, in the words someone would search for>

# The packs this method needs attached. Names, never paths. Every `owner:` of a
# derived slot below must appear here, or nothing will re-decide that slot.
requires:
  - <pack-that-knows-the-code>

# Other methods this one calls, each pinned to a version. Prefer composing over
# copying: an atomisation energy is a total-energy method run three times and a
# subtraction, and a library that copies instead of composing has forty
# near-identical files within six months, one of them wrong.
uses: []

# The container, by digest, never by a mutable tag. Usually the one its pack
# declares — see Architecture.md §3, the container is declared once.
container: null

# ── The three kinds of slot. This is the whole design ────────────────────
#
# A script freezes the numbers. A method freezes the decisions and their owners.
# Replace the slots below entirely; the names are placeholders.

inputs:

  # GIVEN — the user supplies it at instantiation. The system, the question.
  # It carries no value: a value here would be a default nobody agreed to.
  <the-system>:
    kind: given
    type: <structure | float | path | …>
    note: <what the person running this has to provide>

  # DERIVED — re-decided at instantiation by the pack that owns the question.
  # Record the RULE and its OWNER, never the number.
  #
  # `witness` is what the originating run used. It is there so a reader sees the
  # rule and one instance of it at once — NOT so the next run can reuse it. This
  # is the slot that makes a method survive a change of system: a cutoff that
  # follows the species' pseudopotential, a cell that follows the geometry, a
  # spin state that follows the electron count. Copy the number instead and you
  # get an answer that is plausible, wrong, and does not crash.
  <a-parameter-someone-must-decide>:
    kind: derived
    owner: <pack-that-knows-the-code>
    rule: >-
      <how it is decided, in words that pack can act on, and what it depends
      on — the species, the geometry, the functional>
    witness:
      value: <what this run used>
      for: <the case it was used for>

  # FIXED — verified once and frozen. Changing one is a NEW VERSION of the
  # method, not a variant of a run.
  <something-verified-and-frozen>:
    kind: fixed
    value: <the value>
    why: <what verified it, and what would invalidate it>

# ── What must hold ───────────────────────────────────────────────────────
#
# Prose: a human reads these, and an agent turns them into calls at
# instantiation. `post` is the one that matters — without it a wrong answer that
# does not crash passes unremarked, which is the failure this whole architecture
# is about.
checks:
  pre:
    - <what must be true before anything runs>
  gate:
    - <what must be true between steps, so a bad run stops early>
  post:
    - <what makes the result plausible — a sign, a range, a physical limit>

# ── The run this came from, and its test ─────────────────────────────────
#
# Re-running the reference case is the cheapest honest answer to "does this
# still work", and the only mechanical way to notice that a new container digest
# changed something. A method without a capsule is a claim; with one it is a
# reproducible claim, and a reader can verify it by running instead of trusting.
reference:
  case: <the system this was established on>
  capsule: null
  result: null
  literature: null

# §9's one structural human step. A draft the capture gesture wrote has neither.
validated_by: null
validated_on: null
---

## Steps

1. …

Write what was actually done, in order, with the commands as they ran. A reader
correcting this file is the point of the format; a reader who cannot follow it
will rewrite it from scratch instead.

Name the decision points where they occur — "the cutoff comes from the
pseudopotential, see the slot above" — so the prose and the front matter cannot
drift apart.

## What did not work

- …

Negative knowledge is what saves the second day. A script cannot carry it, which
is most of why a script is not enough — and a library of successes only is
publication bias rebuilt at the scale of a laboratory.
