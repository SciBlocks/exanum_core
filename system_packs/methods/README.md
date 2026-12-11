# Methods

The library of methods: which procedure computes which quantity, with which code,
for which class of systems — and which attempts failed.

A **method** is a reusable procedure generalised from one run that worked, kept
as a Markdown file with a machine-readable front matter. The format lives in
`methods/` at the repository root — that is the PACKAGE. The **library** is
`method_library/`, a separate directory, and the separation is not cosmetic: with
the two merged, `template.md` and every `.md` under `src/` and `tests/` were
indexed as methods, and a head agent asked to look for existing work found
`owner/what-this-computes` and planned from placeholders. `_template.md` is the
reference to copy; a leading `_` means "not a method", as `packs/_template/`
already does.

---

## What is particular about this pack

### The graph indexes; the file is the truth

`query_memory` answers *"which method computes an atomisation energy with QE, for
small molecules"*. It holds what is **said about** a method — quantity, code,
system class, slots and their owners, reference capsule, validation — and
`mth:fileAt` points back at the file.

It never holds the procedure. Human legibility is the format's first constraint
and a triple store does not have it, so a copy in the graph would be a second
source of truth and not the one anybody would edit. `read_method` returns the
file **byte for byte**.

That split is also why search may be fuzzy and restitution may not:
`packs/remote_execution` already paid for the rule — *a command line that came
through a model is a paraphrase, and a paraphrased command does not run*.

### The obligatory lookup belongs to the head agent, not to a delegation

`find_method`, `read_method` and `list_methods` are wired **into
`system_packs/conversation`** as well as here, and its prompt makes the check
mandatory: *before planning a calculation, call `find_method`*.

Two reasons, both load-bearing. **Discovery**: a pack reachable only by
delegation is reached only when the head agent already suspects a method exists,
and the user's question ("compute the atomisation energy of N2") contains no word
that says "method". **Paraphrase**: delegating the lookup is fine, delegating the
restitution is not — a delegate's answer is written by its own model.

This pack's lead agent is still worth attaching, for exploration and curation:
*what do we have on QE*, *why did this fail before*. That is a conversation, and
a reworded answer is acceptable in one.

### A failure is a class, not a flag

`mth:Pitfall` is `owl:disjointWith mth:Method`, with its own predicates
(`whileAttempting`, `symptom`, `cause`, `avoidedBy`, `observedIn`). A query for a
method **cannot** return a pitfall — structurally, the way the four surfaces
work, and not by a filter somebody remembers to apply.

So negative knowledge is kept, which matters (a library of successes only is
publication bias rebuilt at the scale of a laboratory), and it enters a context
only when asked for by name. That was the condition: the head agent must never
see a failed thing without knowing it failed.

### `nary`, and it is not a close call

A method fact is the canonical n-ary case: *this* method computes *this*
quantity, with *this* code at *this* digest, for *this* class of systems, at
*this* functional, validated by *this* person, established by *this* capsule. In
binary mode the "for small molecules" and the "at PBE" detach — and those are
precisely the terms that decide whether two results are comparable.

### It learns from itself, and there is no write tool anywhere

Every other pack is taught from documentation written by people who know the
code. This one would learn from its own successes, and its only guard is the
human validating each method once. There is therefore **no `store_method`** in
any surface, including the maintainer's: a method is created by the promotion
gesture — the head agent proposes a draft into its own workspace, a person
corrects it on the review screen, and the platform ingests what was validated.

---

## Known, and not fixed here

**Nothing has been ingested; the graph is empty.** `learn.sh` came from the
scaffold and reads `sources.yaml`, which declares no source — correctly, since
this pack learns from `method_library/` and not from the web. The renderer that
turns a method file into what the extractor reads is **not written**, and that is
deliberate rather than forgotten: the library starts empty, and building an
ingestion against zero input would mean guessing at the extraction quality with
nothing to measure it against — the `dead_letters = 0` problem before the first
row.

Until then `query_memory` answers nothing and the file tools answer everything,
which is the honest state and not a broken one: `find_method` reads the directory
directly.

When it is written, one rule from `sources.yaml` carries over and matters more
here than elsewhere: **one source id per method file, purged before it is
re-read**. A method is edited — a version supersedes another, a slot moves from
derived to fixed — and a re-ingest without `purge_source` leaves both statements
asserted side by side with nothing flagging the contradiction.

**`METHODS_ROOT` is a deployment path, not a per-user one.** It is read at import
by `tools/method_tools.py`, which is per-pack because agent-slapsci gives each
`native:` entry its own module object. But it points at one directory for the
whole deployment, so every user sees one library. That is right for a shared
library and wrong the day methods become personal — the same shape as
`HPC_REMOTE_HOME` in `packs/remote_execution`, and it will need the same fix.
