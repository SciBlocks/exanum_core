# 6 — The user interface

React + Vite, `platform-server/frontend/src/`. Five pages in the sidebar, one
session context, and one rule that governs most of it: **the platform composes
interfaces, it does not rewrite them.**

---

## 6.1 Screen map

```mermaid
flowchart TB
    APP["App.tsx — SessionProvider + Shell"]
    APP --> CH["Chat<br/>the conversation, the transcript, Capitaliser"]
    APP --> PK["Packs<br/>the specialists and their own panels"]
    APP --> ME["Méthodes<br/>the library and the frozen runs"]
    APP --> TE["Terminal<br/>shell + one tab per sidecar, generic environments"]
    APP --> WO["Workspace<br/>the file tree and the smart renderer"]
    CH -.->|"a container launched from Packs<br/>docks under the chat"| DK["DockedContainer"]
    APP -.-> SOON["Provenance · HPC — reserved, disabled"]
```

`SessionProvider` (`session.tsx`) owns what every page needs: the session, the
sidecar list, the generic catalogue, and the actions
(`startSidecar`, `startPackContainer`, `stopSidecar`, `detachTerminal`,
`launchNative`). It polls sidecars every 10 s, and every 2 s while any is
`pulling`, so a chip flips to "running" promptly after a background `.sif` pull.

Pages are kept **mounted and hidden** (`display: none`) rather than unmounted: a
terminal that re-mounts loses its buffer, and a panel iframe that re-mounts
restarts a page that takes tens of seconds to load.

---

## 6.2 Chat — the conversation

The composer, the tool catalogue, the session and cancelling a turn belong to this
platform. **The rendering does not.**

`Transcript.tsx` embeds `public/transcript/` — three files copied **verbatim** from
`agent_slapsci/gui/transcript`, which the desktop GUI renders from too. A browser
calls `window.transcript.setHost(obj)` and the file needs no modification. Events
therefore travel **raw**: native names, no translation layer.

> **Never fork `public/transcript/`.** `index.html` is the one exception, and it is
> a *subtraction*: the copy drops upstream's
> `<script src="qrc:///qtwebchannel/qwebchannel.js">`, which only resolves inside
> Qt. Copy `transcript.css` and `transcript.js` over; diff `index.html` and expect
> exactly that one line.

An earlier bespoke renderer interpreted the stream itself — accumulate text,
open a card on `tool_call_start`, close it on `tool_call_end`. It covered four
event types and dropped everything else: `thinking`, `approval_requested`,
`choice_requested`, and the `agent` field that lets a delegation render as its own
thread instead of interleaved noise.

### What the chat header carries

- **the model and the tools** the turn was actually given, from the `meta` frame;
- **`tools_skipped`** — entries the catalogue offered that a `native:` block cannot
  express. Reported rather than dropped: a tool the user ticked and never got is
  worse than one that was refused out loud;
- **a token counter** — input and output kept apart all the way to the screen
  (different prices, different energy), `null` until the first model call, and
  `null` it stays with a provider that reports none. *Not measured* must not render
  as *measured zero*.

### Stop

The button takes Send's place while a turn runs. It calls **`POST /chat/cancel`
first**, then aborts the stream — never the reverse. Aborting the fetch only drops
the SSE reader; the turn is an `asyncio.Task` on the controller and would keep
calling tools and paying for tokens with nobody watching. Cancelling publishes
`TURN_ENDED`, so the stream ends by itself; the abort is kept only for the case
where the cancel request itself fails.

### A scrollable box inside the transcript makes the page unscrollable

The browser latches a wheel gesture to whatever element first consumes it, so with
the pointer over a capped `overflow: auto` block the page stops dead once that
block hits its own end. Measured on `.tool-out`: 320 px tall, 43 % of the viewport,
six of them in one conversation — reported as *"the chat freezes and I cannot reach
the bottom"*. Fixed upstream by removing the cap; the `<details>` around it was
already doing that job. `.ask-preview` keeps its cap on purpose — its card's
buttons must stay on screen.

### A cut tool result must say it was cut

`MAX_RESULT_CHARS = 4000` bounds what travels to a UI, and `ToolResultInfo` carries
`truncated`, `total_chars` and the whole text as `full`. The renderer showed only
`result`, so a file simply ended mid-sentence and a reader took the truncation for
the content. Fixed upstream.

---

## 6.3 Capitaliser — the promotion dialog

A button beside the composer, opening `MethodReview.tsx` (982 lines — the largest
component, and the one where the gesture actually happens).

```mermaid
flowchart LR
    S1["1 — distil<br/>the transcript of the distiller's own session"]
    S2["2 — review<br/>chosen runs · slots as a form · problems · neighbours"]
    S3["3 — freeze<br/>this session's jobs, attach a capsule"]
    S4["4 — publish<br/>into method_library/"]
    S1 --> S2 --> S3 --> S4
```

Design points, each of which was a bug first:

- **The distiller's failures travel on the stream** as an `error` frame the
  transcript already renders, under the answer that caused it — and `distil()`
  stays on the step showing that transcript instead of advancing to an empty
  editor. A caught, logged and dropped failure showed **no draft and no reason**,
  indistinguishable from a button that does nothing.
- **A `useCallback` with `[]` freezes the props of the FIRST render**, and the chat
  learns its session id from the first `meta` frame. `MethodReview` mounts with the
  page, long before a session exists, so `load` closed over `sessionId = null` for
  good: every request went out empty, the backend answered `this_session: false`
  for every job, and step 3 announced *"no run to freeze in this session"* about a
  session that had just run two — while `distil()`, reading from the render scope,
  carried the very runs the freeze screen could not see.
  **One part of a dialog right and another wrong about the same fact means a stale
  closure, not a backend.**
- **A reload that re-reads the file undoes what the click just attached.**
  `freeze()` set the capsule and then called `load()`, which re-assigns it from the
  draft's `reference.capsule` — null on a fresh draft. Reload first, attach after.
  The general shape: **in a dialog where a state is both fetched and chosen, every
  fetch must be told which of the two it is allowed to win.**
- **The chosen runs are shown first.** Which runs constitute the method is the one
  judgement the distiller makes, and nothing used to display it — so a wrong choice
  (the exploratory attempt instead of the run that established the result) reached
  the library unseen.
- **The slot form goes through the model, in Python** (`POST /methods/promotion/draft/slot`).
  A form rewriting YAML in the browser would be a second implementation of a format
  `methods/model.py` owns — and the first thing it would lose is the body, which
  this format keeps byte for byte.
- **Neighbours are shown above the editor**, because the most frequent correct
  outcome of "save this method" is enriching one that already exists.

---

## 6.4 Packs — the specialists

```mermaid
flowchart TB
    L["List: name · version · description · aliases · surface"]
    L --> C{"container declared?"}
    C -->|yes| RUN["'Lancer' — POST /sessions/{id}/sidecars {pack}<br/>docks under the Chat tab"]
    C -->|no| CONS["consulted only — hpc_infrastructure knows machines it does not run"]
    L --> T["Tabs — RENDERED FROM THE BACKEND'S DESCRIPTORS"]
    T --> P1["Mémoire (always-on-memory graph UI, proxied iframe)"]
    T --> P2["…whatever a future kit declares"]
    T --> P3["Dialogue / … — platform tabs, disabled until decided"]
    L --> ADD["'+' — available containers gathered from every catalogue pack"]
```

**The one rule not to break in `Packs.tsx`:** tabs come from
`GET /packs/{name}/panels`, which the backend gets from `pack_kit.panels`. A kit
arriving tomorrow with an unknown component grows a tab without a line of TSX
changing.

An iframe cannot set an `Authorization` header, and neither can its sub-requests.
So `POST …/open` — a request that *does* carry a real header — starts the panel and
sets a **cookie** scoped to `/`, which the iframe then sends by itself. That cookie
is accepted **only by the panel proxy**, never by `require_user` globally:
widening the whole API's authentication to a cookie would open every POST to CSRF
for the comfort of one iframe.

`POST …/open` is separate from the proxy for a second reason: the front can show
*"démarrage…"* during the tens of seconds the memory server takes to load its
embedding models, instead of a blank iframe.

### The `+` button

`GET /packs/available-containers` merges what every catalogue pack's memory knows,
deduplicated on the image reference **without its tag** — two catalogues describing
the same image describe one installable thing. The pack that named it is kept as
provenance, and `installed_as` names the pack that already wraps it, because
"installed: true" alone would leave the user hunting for which one.

Read **structurally from the graph**, not through `query_memory`: the value of
these rows is that each URL is exact, and a semantic search returns a paraphrase
served by a process that spends tens of seconds loading models.

---

## 6.5 Méthodes — the library and the frozen runs

A **platform page, not a pack panel**. The `pack_kit.panels` contract exists to
embed a library's own interface; the method library ships none, and it is served by
this platform's own `/methods` and `/capsules` routes. Routing it through the entry
point would add an indirection and nothing else.

Two halves, and the second is why the page is worth having:

| half | what it shows |
|---|---|
| **Méthodes** | what exists, with its slots. Opening one returns the file **verbatim** — a summarised procedure is a wrong procedure. Rows say *sans capsule — une affirmation* and *non validée* where those hold. |
| **Capsules** | the frozen runs, each with a **Rejouer** button that runs the acceptance with an empty `$HOME` and shows the **per-result comparison**, never the exit code. |

> This is where *"a reader verifies by re-running instead of trusting"* stops being
> a sentence in a document.

**Browsing is a consultation; capitalising is an action on a session** and lives
beside the composer. There is deliberately no "create a method" button here: it
would be a second path to the same object, and only one of them goes through the
review.

---

## 6.6 Terminal

`xterm.js` over a WebSocket to `gateway-node`. One tab for the persistent shell
container, plus one per sidecar capability:

| capability | tab |
|---|---|
| `terminal` | a PTY tab |
| `web` | an iframe through `/web/{session}/{sidecar}/` — JupyterLab's `base_url` is set to that exact path, trailing slash included |
| `native` | **no tab**: an X11 window appears on the host desktop |

Any terminal can be **detached** into the host's native emulator
(`POST …/detach-terminal`).

**This tab is also where generic environments live.** Python, JupyterLab and Alpine
are not on the Packs page for a good reason — a generic container wraps no code, so
no ontology, no memory, no pack — but "not there" had become "nowhere":
`session.tsx` fetched `/sidecars/catalog` and **no component read it**, so they were
unreachable and `startSidecar` had never had a caller. They live here now, which is
where you go when what you want is a shell. Starting one also declares it as the
default machine, so this is what unblocks the head agent.

---

## 6.7 Workspace

`react-arborist` tree over `/sessions/{id}/workspace/tree`, plus a **smart
renderer** chosen by extension:

| files | renderer |
|---|---|
| `.xyz` `.cif` `.pdb` | 3Dmol.js, interactive 3D |
| `.csv` `.tsv` | TanStack Table — sort, paginate |
| `.md` | Markdown view |
| `.html` | sandboxed iframe (Plotly/Bokeh exports) |
| code / text | Monaco, lazy-loaded, editable |
| images | blob URL |
| anything else | a fallback that says so |

This is the same directory every container binds at its own path, so **what the
user browses is what actually ran**.

---

## 6.8 Tools modal

`ToolsModal.tsx` over `/tools/catalog` and `/me/tools`. Per user: which catalogue
entries are enabled, which functions within them, which API keys are set (write-only
— a secret is never re-served in clear), and **which packs are switched off**.

A pack is installed for the deployment and ruled out per user: the point is to keep
a specialist's vocabulary out of the way when it is not wanted — an infrastructure
pack answering about queues while the user is writing an input file is noise, and
worse, authoritative-sounding noise. Disabled packs are **hidden from `list_packs`
and refused by `use_pack`**, because hiding alone leaves a model free to attach one
by name.

---

## 6.9 Frontend traps worth knowing before editing

**`apiFetch` already prefixes `/api`, and TypeScript will never tell you.**
`auth.ts::buildRequest` does ``fetch(`/api${path}`)``, so `apiFetch("/api/methods")`
requests `/api/api/methods` — it typechecks, it builds, and it 404s at runtime only.
Every call goes `apiFetch("/methods/…")`. The bare `fetch` in `Chat.tsx` for the SSE
stream is the exception and writes the prefix itself.

**`position: absolute; inset: 0` anchors to the viewport when nothing else is
positioned.** `.terminal-host` and `.web-pane-iframe` rely on `.terminal-hosts`
being `position: relative`. Dropped into a new container without one, they covered
the entire screen — which looks like a bug in the new component and is a missing
line in it.

**Gating a control by removing it makes every read of it optional.** The maintainer
UI deletes `[data-capability]` elements the server did not grant. `graphUrl()` still
read the ontology-override input, got `null`, threw, and `loadGraph()` died before
assigning `src`: the graph never appeared, with no visible error. Removal stays the
right call — a greyed-out "Clear All" invites a question whose answer is "that route
does not exist in this process" — but every `getElementById` on a gated element must
tolerate `null`.

**pyvis fetches from the network unless told otherwise.** Its default
`cdn_resources="local"` emits a relative `<script src="lib/bindings/utils.js">`
beside a file `render_net` reads and then deletes, plus vis-network from cdnjs. Use
`in_line`. On a closed network the failure is not an error but a **hang**: each
request waits out its timeout, and a graph that takes twenty seconds reads as broken.
</content>
