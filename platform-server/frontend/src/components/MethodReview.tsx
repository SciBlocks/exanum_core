/* The review screen of the promotion gesture.
 *
 * All the value of "save this method" is here. The click only asks the agent to
 * distil a draft; this is where a person sees the slots, corrects the
 * justifications, and strikes out whatever the agent laundered into a rule that
 * was in fact an accident. A screen that just wrote the draft away would be the
 * §9 failure — somebody clicking yes has stopped validating.
 *
 * IT IS A DIFF EDITOR, NOT A CREATION FORM, and that is deliberate rather than
 * decorative. Updating a method — "this deviation happened twice, fold it in" —
 * will outweigh creating one within months, and the two are the same screen only
 * if it was built as a diff from the start. When the draft's id already exists,
 * the previous version is fetched and shown line by line against it.
 *
 * The neighbours come first, above the editor, for the reason the library exists
 * to survive: making capture pleasant manufactures a pile. The most frequent
 * correct outcome of this screen is NOT creating a method — it is noticing that
 * one already covers the ground and adding a reference case to it.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, getToken } from "../auth";
import Transcript, { type TranscriptHandle } from "./Transcript";

type Problem = { level: string; where: string; message: string };
type Neighbour = {
  qualified: string;
  title: string;
  score: number;
  because: string[];
  path: string;
};

type Capsule = {
  capsule_id: string;
  created_at?: string;
  intent?: string;
  machine?: string;
  replayable?: boolean;
  external_references?: string[];
  this_session?: boolean;
};

type Job = {
  handle: string;
  machine?: string;
  label?: string;
  submitted?: string;
  frozen?: boolean;
  this_session?: boolean;
};

type Draft = {
  found: boolean;
  path?: string;
  content?: string;
  parsed?: boolean;
  reason?: string;
  qualified?: string;
  id?: string;
  version?: string;
  already_exists?: boolean;
  existing_versions?: string[];
  problems?: Problem[];
  neighbours?: Neighbour[];
  slots?: Record<string, { kind: string } & Record<string, unknown>>;
  //: The packs a `derived` slot may name — offered as a choice, because
  //: `owner: ''` is what a model writes when asked to remember a name.
  requires?: string[];
  //: What the draft chose to execute. The commands and files come from the
  //: platform's record; WHICH runs make up the method is the distiller's
  //: judgement, and it is the one thing this screen never showed.
  steps?: { name: string; command: string; container: string | null }[];
  files?: Record<string, string>;
  capsule?: string | null;
  available_capsules?: Capsule[];
};

/** The fields each kind of slot carries, and what to call them in French.
 *  Mirrors `promotion.SLOT_FIELDS`; the backend is what enforces it. */
const SLOT_FIELDS: Record<string, { key: string; label: string; hint: string }[]> = {
  given: [
    { key: "type", label: "type", hint: "structure, float, path…" },
    { key: "unit", label: "unit", hint: "Ry, eV, Å…" },
    { key: "note", label: "note", hint: "what the person must provide" },
  ],
  derived: [
    { key: "rule", label: "rule", hint: "how it is decided — never this run's number" },
  ],
  fixed: [
    { key: "value", label: "value", hint: "what is frozen" },
    { key: "why", label: "why", hint: "what verified it, what would invalidate it" },
  ],
};

const KIND_ORDER = ["given", "derived", "fixed"] as const;

/** Line-level diff, longest common subsequence. Small on purpose: a dependency
 *  for this would be a dependency to keep, and the shape below is what the
 *  screen needs — same, added, removed, in order. */
type Line = { kind: "same" | "add" | "del"; text: string };

function diffLines(before: string, after: string): Line[] {
  const a = before.split("\n");
  const b = after.split("\n");
  const lcs: number[][] = Array.from({ length: a.length + 1 }, () =>
    new Array(b.length + 1).fill(0),
  );
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i][j] =
        a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: Line[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ kind: "same", text: a[i] });
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.push({ kind: "del", text: a[i] });
      i++;
    } else {
      out.push({ kind: "add", text: b[j] });
      j++;
    }
  }
  while (i < a.length) out.push({ kind: "del", text: a[i++] });
  while (j < b.length) out.push({ kind: "add", text: b[j++] });
  return out;
}

const KIND_HELP: Record<string, string> = {
  given: "supplied by the user at instantiation",
  derived:
    "re-decided at instantiation by the owning pack. The witness is what the original run used — never a default value.",
  fixed: "verified once and frozen. Changing it makes a new version.",
};

/** One slot, as a form.
 *
 * The kind is three buttons and not a text field, and `owner` is a select over
 * `requires` and not a text field, because those are the two mistakes a
 * distiller actually makes: `owner: ''` on a `derived` slot, and `fixed` with
 * nothing frozen. A shape you cannot express is a shape you cannot get wrong.
 *
 * Local state for the text, committed on blur — sending every keystroke through
 * the model would rewrite the whole draft on each letter and fight the cursor.
 */
function SlotCard({
  name,
  slot,
  requires,
  problems,
  onChange,
}: {
  name: string;
  slot: { kind: string } & Record<string, unknown>;
  requires: string[];
  problems: Problem[];
  onChange: (kind: string, fields: Record<string, unknown>) => void;
}) {
  const fieldsOf = (s: Record<string, unknown>) => {
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(s)) {
      if (key !== "kind" && s[key] !== null && s[key] !== undefined) out[key] = s[key];
    }
    return out;
  };
  const [draftFields, setDraftFields] = useState<Record<string, unknown>>(fieldsOf(slot));

  useEffect(() => setDraftFields(fieldsOf(slot)), [slot]);

  const commit = (over: Record<string, unknown> = {}, kind = slot.kind) =>
    onChange(kind, { ...draftFields, ...over });

  return (
    <div className={`slot-card${problems.length ? " has-problem" : ""}`}>
      <div className="slot-card-head">
        <code>{name}</code>
        <div className="slot-kinds">
          {KIND_ORDER.map((k) => (
            <button
              key={k}
              type="button"
              className={`slot-kind slot-${k}${slot.kind === k ? " is-current" : ""}`}
              // Changing the kind drops the fields of the old one: they belong
              // to it. The backend refuses the ones that do not fit anyway.
              onClick={() => slot.kind !== k && onChange(k, {})}
            >
              {k}
            </button>
          ))}
        </div>
      </div>
      <p className="method-because">{KIND_HELP[slot.kind] ?? ""}</p>

      {slot.kind === "derived" && (
        <label className="slot-field">
          <span>decided by</span>
          <select
            value={String(slot.owner ?? "")}
            onChange={(e) => commit({ owner: e.target.value })}
          >
            <option value="">— no pack —</option>
            {requires.map((pack) => (
              <option key={pack} value={pack}>
                {pack}
              </option>
            ))}
          </select>
          {!slot.owner && (
            <span className="method-because">
              No pack owns this rule&nbsp;? Then this slot is{" "}
              <strong>given</strong>&nbsp;: nobody will re-decide it.
            </span>
          )}
        </label>
      )}

      {(SLOT_FIELDS[slot.kind] ?? []).map((f) => (
        <label className="slot-field" key={f.key}>
          <span>{f.label}</span>
          <textarea
            rows={f.key === "rule" || f.key === "note" ? 2 : 1}
            spellCheck={false}
            placeholder={f.hint}
            value={String(draftFields[f.key] ?? "")}
            onChange={(e) =>
              setDraftFields((cur) => ({ ...cur, [f.key]: e.target.value }))
            }
            onBlur={() => commit()}
          />
        </label>
      ))}

      {slot.kind === "derived" && slot.witness != null && (
        <p className="method-because">
          Witness&nbsp;: <code>{JSON.stringify(slot.witness)}</code> — a recorded
          measurement, never a default value.
        </p>
      )}

      {problems.map((p, i) => (
        <p key={i} className={`problem-${p.level}`}>
          {p.message}
        </p>
      ))}
    </div>
  );
}

export function MethodReview({
  open,
  sessionId,
  token,
  onClose,
  onPromoted,
}: {
  open: boolean;
  sessionId?: string | null;
  token?: string | null;
  onClose: () => void;
  onPromoted?: (name: string) => void;
}) {
  // Three steps, and the screen says which one you are on. The gesture was
  // unreadable when it dropped somebody straight into a YAML editor with no
  // statement of what they were being asked to do.
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [distilling, setDistilling] = useState(false);
  const distillRef = useRef<TranscriptHandle | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [content, setContent] = useState("");
  const [previous, setPrevious] = useState<string | null>(null);
  const [showDiff, setShowDiff] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [done, setDone] = useState<string | null>(null);
  // Which frozen run this method was distilled from. Offered, never chosen for
  // them: attaching the wrong one makes the method's own test pass against
  // something it does not describe.
  const [capsule, setCapsule] = useState<string>("");
  const [jobs, setJobs] = useState<Job[]>([]);
  // What the frozen run was given — the candidates the method carries. From the
  // CAPSULE and not from the workspace: those are the bytes that actually ran,
  // while the workspace may have moved on (an agent rewriting a script between
  // two attempts is the normal case, not an edge one).
  const [inputs, setInputs] = useState<{ name: string; size: number }[]>([]);
  const [runFiles, setRunFiles] = useState<string[]>([]);
  const [docs, setDocs] = useState<string>("");
  const [freezing, setFreezing] = useState<string | null>(null);

  const load = useCallback(async (): Promise<Draft | null> => {
    setLoading(true);
    setError(null);
    let loaded: Draft | null = null;
    try {
      const resp = await apiFetch(
        `/methods/promotion/draft?session_id=${encodeURIComponent(sessionId ?? "")}`,
      );
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const body = (await resp.json()) as Draft;
      loaded = body;
      setDraft(body);
      if (body.found && body.content !== undefined) setContent(body.content);
      setProblems(body.problems ?? []);
      setCapsule(body.capsule ?? "");

      // The runs that could still be frozen. Offered here rather than in a
      // modal of their own: this is the moment somebody is already deciding
      // which run the draft describes.
      const list = await apiFetch(
        `/capsules/jobs?session_id=${encodeURIComponent(sessionId ?? "")}`,
      );
      setJobs(list.ok ? (((await list.json()).jobs as Job[]) ?? []) : []);

      // The previous version, when there is one — this is what makes the screen
      // a diff rather than a form.
      if (body.already_exists && body.id) {
        const older = body.existing_versions?.[0];
        const at = older ? `?version=${encodeURIComponent(older)}` : "";
        const one = await apiFetch(`/methods/${body.id}${at}`);
        setPrevious(one.ok ? ((await one.json()).content as string) : null);
      } else {
        setPrevious(null);
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
    return loaded;
    // `sessionId` and nothing else. It used to be `[]`, which froze this
    // callback around the value at MOUNT — and the chat only learns its session
    // id from the first `meta` frame, so that value was null forever. Both
    // requests above then went out with an empty `session_id`: the backend
    // answered `this_session: false` for every job, the freeze list filtered
    // them all out, and step 3 said "aucun run à geler" about a session that
    // had just run two. `distil()` reads `sessionId` from the render scope, so
    // it was right — which is why the draft carried the runs the freeze screen
    // could not see.
  }, [sessionId]);

  // Two effects, because they answer to different things. Opening the dialog
  // resets where you are in it; the session becoming known reloads what it
  // shows — and must not send you back to step 1 while you are reading step 3.
  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  useEffect(() => {
    if (open) {
      setDone(null);
      setStep(1);
    }
  }, [open]);

  /* Distil, in a session of its own.
   *
   * `/methods/promotion/distil` runs the head agent under a separate key, so
   * this conversation's history is untouched: reading a template and writing a
   * draft are machinery, and replaying them into every later turn is how a
   * context fills with things nobody asked about. The stream is rendered
   * read-only below — the same renderer as the chat, with no composer. */
  async function distil() {
    setDistilling(true);
    setError(null);
    distillRef.current?.reset();
    try {
      const t = await getToken();
      const resp = await fetch("/api/methods/promotion/distil", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${t}`,
          Accept: "text/event-stream",
        },
        body: JSON.stringify({ session_id: sessionId ?? null }),
      });
      if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      for (;;) {
        const { value, done: finished } = await reader.read();
        if (finished) break;
        buffer += decoder.decode(value, { stream: true });
        let idx: number;
        while ((idx = buffer.indexOf("\n\n")) !== -1) {
          for (const line of buffer.slice(0, idx).split("\n")) {
            if (!line.startsWith("data: ")) continue;
            try {
              distillRef.current?.push(JSON.parse(line.slice(6)));
            } catch {
              /* a frame we cannot read is not worth failing the dialog for */
            }
          }
          buffer = buffer.slice(idx + 2);
        }
      }
      // Only when there IS one. A distillation that wrote nothing used to send
      // the person to step 2 — "aucun brouillon" — and away from the transcript
      // where the answer, and the reason it could not be converted, are still
      // on screen. Staying is what makes the failure readable.
      const body = await load();
      if (body?.found) setStep(2);
    } catch (err) {
      setError(String(err));
    } finally {
      setDistilling(false);
    }
  }

  const diff = useMemo(
    () => (previous ? diffLines(previous, content) : null),
    [previous, content],
  );

  const blocking = problems.filter((p) => p.level === "error");

  /** Correct one slot, through the model.
   *
   * The two mistakes a distiller actually makes — a `derived` slot with no
   * owner, a `fixed` slot with no value — are SHAPE mistakes, and a form is
   * what makes a shape impossible to get wrong. The rewrite happens on the
   * server because doing it here would need a YAML writer that preserves the
   * body byte for byte: a second implementation of a format `methods/model.py`
   * already owns. */
  async function editSlot(name: string, kind: string, fields: Record<string, unknown>) {
    setError(null);
    try {
      const resp = await apiFetch("/methods/promotion/draft/slot", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, name, kind, fields }),
      });
      const body = await resp.json();
      if (!resp.ok) {
        setError(body?.detail?.message ?? `HTTP ${resp.status}`);
        return;
      }
      setContent(body.content as string);
      setDraft((cur) => (cur ? { ...cur, ...(body as Draft) } : cur));
      setProblems((body.problems as Problem[]) ?? []);
    } catch (err) {
      setError(String(err));
    }
  }

  /** Fetch a job's run directory and freeze it. The server does the fetch —
   *  "the agent may have fetched it somewhere" is not a closure. */
  async function freeze(handle: string) {
    setFreezing(handle);
    setError(null);
    try {
      const resp = await apiFetch("/capsules", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ handle }),
      });
      const body = await resp.json();
      if (!resp.ok) {
        setError(typeof body?.detail === "string" ? body.detail : `HTTP ${resp.status}`);
        return;
      }
      // ORDER MATTERS, and it cost a published method its capsule. `load()`
      // re-reads the draft and assigns `capsule` from the FILE's
      // `reference.capsule`, which a fresh draft does not have — so setting it
      // before the reload had the reload undo the freeze, silently, and
      // `promote` then posted `capsule: null` with `run_files: null` behind it.
      // Reload first (the new capsule must appear in the list and the job must
      // show as frozen), attach after.
      await load();
      setCapsule(body.capsule_id as string);
      await loadInputs(body.capsule_id as string);
    } catch (err) {
      setError(String(err));
    } finally {
      setFreezing(null);
    }
  }

  /** The frozen run's inputs, pre-selected: what it was given is what the
   *  method carries, unless somebody says otherwise. */
  const loadInputs = useCallback(async (id: string) => {
    if (!id) {
      setInputs([]);
      setRunFiles([]);
      return;
    }
    const resp = await apiFetch(`/capsules/${id}/inputs`);
    if (!resp.ok) return;
    const list = ((await resp.json()).inputs ?? []) as { name: string; size: number }[];
    setInputs(list);
    setRunFiles(list.map((i) => i.name));
  }, []);

  useEffect(() => {
    if (open && capsule) void loadInputs(capsule);
  }, [open, capsule, loadInputs]);

  async function promote(overwrite: boolean) {
    setLoading(true);
    setError(null);
    try {
      const resp = await apiFetch("/methods/promotion/promote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content,
          overwrite,
          capsule: capsule || null,
          // Only with a capsule attached: without a frozen run there is nothing
          // authoritative to copy from, and the draft's own staging stands.
          run_files: capsule ? runFiles : null,
          docs: docs.split("\n").map((d) => d.trim()).filter(Boolean),
        }),
      });
      const body = await resp.json();
      if (!resp.ok) {
        const detail = body?.detail ?? {};
        setError(detail.message ?? `HTTP ${resp.status}`);
        setProblems(detail.problems ?? []);
        return;
      }
      setDone(body.name as string);
      onPromoted?.(body.name as string);
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }

  if (!open) return null;

  const blockingCount = blocking.length;
  // The runs of THIS session that are not frozen yet — the only ones that can
  // honestly establish the method being written.
  const sessionJobs = jobs.filter((j) => !j.frozen && j.this_session !== false);
  // Which nothing is it? "This session submitted nothing" and "this session's
  // runs are all frozen" and "the runs I know of belong elsewhere" are three
  // different situations, and one sentence for all three sent somebody looking
  // for a bug in a calculation that had run perfectly.
  const mine = jobs.filter((j) => j.this_session !== false);
  const chosen = draft?.available_capsules?.find((c) => c.capsule_id === capsule);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal method-review" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Capitalize this session</h2>
          <button className="modal-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>

        {/* What this dialog is for, in one sentence, before anything else. The
            gesture was unreadable when it opened on a YAML editor. */}
        <p className="method-lede">
          Turn what you have just done into a <strong>method</strong>&nbsp;:
          a reusable procedure for another system, which you review and
          sign before it enters the library.
        </p>

        <ol className="method-steps">
          <li className={step === 1 ? "is-current" : step > 1 ? "is-done" : ""}>
            <span>1</span> The agent drafts a version
          </li>
          <li className={step === 2 ? "is-current" : step > 2 ? "is-done" : ""}>
            <span>2</span> You correct it
          </li>
          <li className={step === 3 ? "is-current" : ""}>
            <span>3</span> You validate it
          </li>
        </ol>

        <div className="modal-body">
          {error && <div className="modal-error">{error}</div>}
          {done && (
            <div className="method-done">
              Published&nbsp;: <code>{done}</code>. You are its validator —
              it is visible in the <strong>Methods</strong> tab.
            </div>
          )}

          {/* ── Step 1 ─────────────────────────────────────────────── */}
          {step === 1 && (
            <section className="method-stage">
              <p>
                The agent will re-read this session — rebuilt from its provenance, not from the current conversation — and draft a version from it. <strong>This happens here, in its own session</strong>&nbsp;:
                your conversation is not touched.
              </p>
              <button
                className="btn btn-primary"
                disabled={distilling}
                onClick={() => void distil()}
              >
                {distilling ? "Drafting…" : draft?.found ? "Redo the draft" : "Draft the version"}
              </button>
              {draft?.found && !distilling && (
                <button className="btn btn-ghost" onClick={() => setStep(2)}>
                  Resume the existing draft
                </button>
              )}

              <div className="method-distill">
                {token && (
                  <Transcript
                    token={token}
                    theme="light"
                    onReady={(h) => (distillRef.current = h)}
                  />
                )}
              </div>
            </section>
          )}

          {/* ── Step 2 ─────────────────────────────────────────────── */}
          {step === 2 && (
            <section className="method-stage">
              {!draft?.found && (
                <div className="method-empty">
                  No draft yet. Go back to step&nbsp;1.
                </div>
              )}
              {draft?.parsed === false && (
                <div className="modal-error">
                  The draft is not a method&nbsp;: {draft.reason}.
                  Correct it below.
                </div>
              )}

              {draft?.neighbours && draft.neighbours.length > 0 && (
                <div className="method-neighbours">
                  <h3>First of all&nbsp;: this already exists</h3>
                  <p className="method-hint">
                    Improving an existing method makes it more reliable. Creating a near-identical one
                    makes the library unreadable. If one of these does the same work, reuse its
                    identifier below rather than publishing a new one.
                  </p>
                  <ul>
                    {draft.neighbours.map((n) => (
                      <li key={n.qualified}>
                        <code>{n.qualified}</code> {n.title && <>— {n.title}</>}
                        <span className="method-because"> {n.because.join(" ; ")}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* WHAT THE DRAFT CHOSE TO RUN, before the slots. A session
                  contains attempts; which of its runs make up the method is the
                  distiller's judgement, and until now nothing on this screen
                  showed it — so retaining the exploratory attempt instead of the
                  run that established the result reached the library unseen.
                  The commands themselves are read from the platform's record,
                  so they are evidence and not a paraphrase. */}
              {draft?.steps && draft.steps.length > 0 && (
                <div className="method-runs">
                  <h3>What the method runs</h3>
                  <p className="method-hint">
                    Taken word for word from the job registry. What the agent chose is <em>which</em> of your runs make up the
                    method — check that it did not keep a trial run.
                  </p>
                  <ol className="method-steps-list">
                    {draft.steps.map((s, i) => (
                      <li key={i}>
                        <strong>{s.name || `step ${i + 1}`}</strong>
                        <code className="method-command">{s.command}</code>
                        {s.container && (
                          <span className="method-because"> · {s.container}</span>
                        )}
                      </li>
                    ))}
                  </ol>
                  {draft.files && Object.keys(draft.files).length > 0 && (
                    <p className="method-because">
                      Emporte&nbsp;: {Object.keys(draft.files).join(", ")}
                    </p>
                  )}
                </div>
              )}

              {draft?.slots && Object.keys(draft.slots).length > 0 && (
                <div className="method-slots">
                  <h3>The decision points</h3>
                  <p className="method-hint">
                    This is what to re-read. A slot{" "}
                    <span className="slot-kind slot-derived">derived</span> doit
                    must carry <em>the rule</em> and the pack that decides it — not this run's
                    number. If you see a number disguised as a rule,
                    correct it&nbsp;: it is what will give a wrong yet
                    plausible result on the next system.
                  </p>
                  {Object.entries(draft.slots).map(([name, slot]) => (
                    <SlotCard
                      key={name}
                      name={name}
                      slot={slot}
                      requires={draft.requires ?? []}
                      problems={problems.filter((p) => p.where === `inputs.${name}`)}
                      onChange={(kind, fields) => void editSlot(name, kind, fields)}
                    />
                  ))}
                </div>
              )}

              {/* What is left: the problems that belong to no slot. The ones
                  that do are shown on their own card, where the field that
                  causes them is — a list at the top made a person match a name
                  against a form by eye. */}
              {problems.filter((p) => !p.where.startsWith("inputs.")).length > 0 && (
                <div className="method-problems">
                  <h3>
                    {blockingCount > 0
                      ? "To fix before publishing"
                      : "Flagged — does not block publishing"}
                  </h3>
                  <ul>
                    {problems
                      .filter((p) => !p.where.startsWith("inputs."))
                      .map((p, i) => (
                        <li key={i} className={`problem-${p.level}`}>
                          <code>{p.where}</code> — {p.message}
                        </li>
                      ))}
                  </ul>
                </div>
              )}

              {draft?.found && (
                <div className="method-editor">
                  <div className="method-editor-head">
                    <h3>
                      Le brouillon
                      {draft.qualified && <> — <code>{draft.qualified}</code></>}
                    </h3>
                    {previous && (
                      <label className="method-toggle">
                        <input
                          type="checkbox"
                          checked={showDiff}
                          onChange={(e) => setShowDiff(e.target.checked)}
                        />
                        Compare with the previous version
                      </label>
                    )}
                  </div>
                  {previous && showDiff && diff && (
                    <pre className="method-diff">
                      {diff.map((line, i) => (
                        <div key={i} className={`diff-${line.kind}`}>
                          <span className="diff-mark">
                            {line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}
                          </span>
                          {line.text}
                        </div>
                      ))}
                    </pre>
                  )}
                  <textarea
                    className="method-textarea"
                    value={content}
                    spellCheck={false}
                    onChange={(e) => setContent(e.target.value)}
                    rows={18}
                  />
                </div>
              )}
            </section>
          )}

          {/* ── Step 3 ─────────────────────────────────────────────── */}
          {step === 3 && (
            <section className="method-stage">
              <h3>Freeze the run that establishes it</h3>
              {/* Leading with the freeze rather than with a dropdown, because
                  freezing afterwards is not the same thing: a run frozen later
                  may come from another session, after something changed, and
                  the method would point at a run that did not produce it. That
                  is why the list below is the runs OF THIS SESSION. */}
              <p>
                A method without a frozen run is an <strong>assertion</strong>.
                With one, it is reproducible&nbsp;: a reader verifies it by
                replaying it, and that is also its test when the container image
                changes.
              </p>
              <p className="method-hint">
                Freezing must happen <strong>now</strong>, not later.
                A run frozen afterwards may come from another session, after
                something changed — the method would then point to a run that
                did not produce it. The runs offered are those of this
                session.
              </p>

              {sessionJobs.length > 0 ? (
                <ul className="method-jobs">
                  {sessionJobs.map((j) => (
                    <li key={j.handle}>
                      <code>{j.handle}</code>
                      {j.machine && <span className="method-because"> · {j.machine}</span>}
                      {j.label && (
                        <span className="method-because"> · {j.label.slice(0, 48)}</span>
                      )}
                      <button
                        className="btn btn-primary btn-inline"
                        disabled={freezing !== null}
                        onClick={() => void freeze(j.handle)}
                      >
                        {freezing === j.handle ? "Gel…" : "Geler et attacher"}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="method-because">
                  {mine.length > 0
                    ? "All the runs of this session are frozen — the one that establishes the method is to be chosen below."
                    : jobs.length > 0
                      ? `This session submitted no run. The ${jobs.length} known runs come from other sessions: you can attach one below, but it probably did not produce this method.`
                      : "No run has ever been submitted — the method will be published without a capsule, and will stay so."}
                </p>
              )}

              {draft?.available_capsules && draft.available_capsules.length > 0 && (
                <>
                  <h3>Attached</h3>
                  <select
                    className="method-capsule-select"
                    value={capsule}
                    onChange={(e) => setCapsule(e.target.value)}
                  >
                    <option value="">— none —</option>
                    {draft.available_capsules.map((c) => (
                      <option key={c.capsule_id} value={c.capsule_id}>
                        {c.this_session ? "✓ this session · " : "⚠ other session · "}
                        {c.capsule_id}
                        {c.machine ? ` · ${c.machine}` : ""}
                        {c.replayable === false ? " · incomplete" : ""}
                      </option>
                    ))}
                  </select>
                  {chosen && chosen.this_session === false && (
                    <p className="methods-warn">
                      This capsule comes from another session. It probably did not
                      produce this method&nbsp;— check before publishing.
                    </p>
                  )}
                </>
              )}

              {capsule && inputs.length > 0 && (
                <>
                  <h3>What the method carries</h3>
                  <p className="method-hint">
                    Taken from the capsule&nbsp;: the bytes that actually ran,
                    not what your workspace contains now.
                  </p>
                  <ul className="method-files">
                    {inputs.map((f) => (
                      <li key={f.name}>
                        <label>
                          <input
                            type="checkbox"
                            checked={runFiles.includes(f.name)}
                            onChange={(e) =>
                              setRunFiles((cur) =>
                                e.target.checked
                                  ? [...cur, f.name]
                                  : cur.filter((n) => n !== f.name),
                              )
                            }
                          />
                          <code>{f.name}</code>
                          <span className="method-because"> · {f.size} o</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                  <p className="method-hint">
                    Unticking <strong>changes what runs</strong>. If a
                    command names the file, publication will be refused —
                    nothing would put it in the run directory.
                  </p>

                  <h3>What accompanies it, for the reader</h3>
                  <p className="method-hint">
                    A README, a note on the physics, a plotting script.
                    Paths in your workspace, one per line. These
                    files <strong>change nothing in the execution</strong>&nbsp;:
                    they are never put in the run directory.
                  </p>
                  <textarea
                    className="method-textarea"
                    rows={3}
                    spellCheck={false}
                    placeholder="NOTES.md"
                    value={docs}
                    onChange={(e) => setDocs(e.target.value)}
                  />
                </>
              )}

              <p className="method-hint">
                By publishing, <strong>you sign</strong>&nbsp;: your name and the
                date go into the file. This is the only moment a human
                validates a method.
              </p>
            </section>
          )}
        </div>

        <div className="modal-footer">
          <span className="modal-hint">
            {step === 2 && blockingCount > 0
              ? "Errors prevent publication."
              : step === 2
                ? "Re-read the derived slots in particular."
                : ""}
          </span>
          <div className="method-actions">
            <button className="btn btn-ghost" onClick={onClose}>
              Close
            </button>
            {step > 1 && (
              <button className="btn btn-ghost" onClick={() => setStep((s) => (s - 1) as 1 | 2)}>
                Retour
              </button>
            )}
            {step === 2 && (
              <button
                className="btn btn-primary"
                // A draft that does not parse has NO problems — `review` returns
                // none, because it never got a method to validate. So the count
                // was zero and this button was enabled, walking the person to
                // step 3 to be refused there instead of here.
                disabled={!draft?.found || blockingCount > 0 || draft?.parsed === false}
                onClick={() => setStep(3)}
              >
                Suivant — geler le run
              </button>
            )}
            {step === 3 && draft?.already_exists && (
              <button
                className="btn btn-ghost"
                disabled={loading || !content.trim()}
                onClick={() => void promote(true)}
                title="Replace the existing version. Use only if nobody has cited it."
              >
                Remplacer
              </button>
            )}
            {step === 3 && (
              <button
                className="btn btn-primary"
                disabled={loading || !content.trim() || blockingCount > 0}
                onClick={() => void promote(false)}
              >
                Valider et publier
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default MethodReview;
