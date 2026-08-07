# Pack template

The `.tmpl` files here are what `pack_kit.scaffold` copies and substitutes. They
are the source of a generated pack — including its comments, which are half of
what a maintainer receives. Do not delete them: the constructor refuses to run
rather than fall back on strings baked into Python.

The leading underscore keeps this directory out of
`pack_kit.registry.list_installed()`, so it is never offered to a head agent.

    # the form — same theme as the platform, on the loopback only
    uv run python -m pack_kit.scaffold --web

    # or in one line
    uv run python -m pack_kit.scaffold --name my_code \
        --description "What it knows, and when to call it." \
        --container oras://…/my_code.sif --digest sha256:… \
        --source url=https://…,mode=site

Either writes the eight files below, links `learn.sh` (never copies it) and
creates `memory/` and `sandbox/`. What comes out **runs**; what it **knows** is
still to be written — the constructor says so, and lists what is left.

    config.yaml  config_admin.yaml  sources.yaml  .gitignore  learn.sh
    ontology/schema.ttl  prompts/lead.md  prompts/curator.md

Fabricating is not installing. This makes a pack; bringing in a pack that already
exists elsewhere is a different gesture, and it belongs to the platform.

---

## What a pack is

A specialist agent shipped as **machinery**: prompts, an ontology, a memory, and
optionally tools and skills. It never ships a model — the host decides which LLM
serves it, the user's own choice first (`pack_kit.llm_policy`).

Its identity, when it wraps a container, is that image's **digest**. Never its
tag: `latest` is mutable, and two runs six months apart under the same tag are
not comparable.

## Four surfaces, four audiences

|  | who | what |
|---|---|---|
| `config.yaml` | **user** | read-only on the memory, no network |
| `config_admin.yaml` | maintainer | web, ingestion, purge — exploration and curation |
| `learn.sh` | maintainer | bulk ingestion of declared sources, deterministic |
| `pack_kit.serve` | maintainer | inspect the graph, arbitrate merges, inject by hand |

`use_pack` loads **only `config.yaml`**. A user's conversation cannot reach the
scraper, whatever the model asks for — that is structural, not a policy.

    uv run agent-slapsci -c config_admin.yaml --terminal   # curate
    ./learn.sh --list                                      # what is declared
    ./learn.sh                                             # ingest it all
    ./learn.sh --coreference                               # merge duplicates (cron)
    uv run python -m pack_kit.serve .                      # the maintainer UI

---

## What the constructor cannot write for you

The form fills in the name, the container, the mode and the sources. These are
what remain, and a pack that skips them answers in generalities:

1. **`ontology/schema.ttl`** — rename the classes to the nouns of your domain.
   The template ships `Tool`, `Parameter`, `Context`, `Recipe`, `Prescription`,
   `Pitfall`: a shape, not a vocabulary. A generic schema yields a generic
   memory. See below.
2. **`prompts/lead.md`** — its **first paragraph** becomes the agent's
   description, which is what a head agent reads to decide whether to delegate
   here. Write it as *when to call this*, not as *what this is*. Then replace the
   generic advice with the traps of your domain: name the mistake, the symptom,
   and what it silently corrupts.
3. **`sources.yaml`** — the `learn:` text of each source, which the constructor
   only stubs. Vague there, vague in memory.
4. **`extraction_guide.md`** — optional, and not generated: canonical spellings,
   units, what to ignore. The QE pack has one; add it when the same disagreement
   keeps coming back.

Then: `uv run agent-slapsci --validate -c config.yaml` must exit 0, and the
memory is still empty until `./learn.sh` has run.

---

## Writing the ontology

`nary_extractor` derives its frames from `rdfs:domain`: a class that is the
domain of at least one property becomes a **pivot** the model may emit as a
whole situation; a class that is never a domain is a **leaf** it merely names.
The shape of the schema decides what can be extracted at all — a single
misplaced `rdfs:domain` turns a leaf into a frame.

**Choose `triplet_mode` from the shape of your domain**, in both configs:

- `nary` when facts tie several things together in one context — *"ecutrho is 8
  to 12× ecutwfc **for a PAW**"*. Binary extraction hangs the value straight off
  the parameter and the "for a PAW" ends up on a different subject, tied to
  nothing. Measured on the QE pack: 133 domain violations out of 211 triplets
  before, 0 out of 198 after.
- `binary` when facts are naturally pairwise — *"this node has that CPU"*. The
  HPC pack stays binary for exactly this reason.

Keep it small, and instantiate almost nothing: parameters, units and elements are
**learned**, not declared. Only enumerations the machinery itself queries belong
in the file.

## Writing sources

Two ways to reach a source:

    - id: some-page
      url: "https://…"
      mode: page          # page = fetch it | site = crawl under this prefix

    - id: some-centre
      fetcher: "{here}/../../path/to/scraper.py::fetch_thing"
      fetcher_args: {max_depth: 2, detect_changes: true}
      fetcher_env: {SOME_VAR: "{here}/memory/hashes.json"}

Use `fetcher:` when a hand-written scraper knows the site's layout, and above all
when it does **change detection**: a page that has not moved is skipped before
any LLM call, which is the difference between a cheap weekly refresh and a full
re-ingestion every time.

The `learn:` text of each source goes into the filter prompt verbatim. It is the
difference between "ingest this page" and "ingest the things from this page that
will be asked about later".

---

## Producing a file that has to travel

This is the part packs get wrong. See `skills/producing-an-artifact/SKILL.md`.

In short: an agent that produces a Python function, an input deck or a script
writes it into **its compartment of the shared workspace** — `use_pack` passes
that as the agent's `workdir` — and reports its **absolute path**. Never the
contents: a delegated agent's output travels back through the model's text and
can come back altered.

Without a shared workspace configured (`PACK_KIT_WORKSPACE`), the pack falls back
to its own `sandbox/`, and what it writes cannot be handed on. `use_pack` says so
in its result.

---

## What NOT to put in a pack

- **An ingesting agent.** There was one; it crawled, read one file, and wrote a
  single summary of its own making — one memory from a 41 KB page. `learn.sh`
  runs a deterministic pipeline instead: one stateless call per page, the
  ontology in the prompt, one `add_text` per page.
- **A copy of `learn.sh`.** Symlink it. Two copies of one script diverge within
  a day; this one already did.
- **A model.** See the header.
- **The container's own facts.** Registry paths and pull commands belong to a
  container pack, not to a code's schema. Pointing a container page at a
  calculation ontology yielded 3 triplets from a 41 KB page.
