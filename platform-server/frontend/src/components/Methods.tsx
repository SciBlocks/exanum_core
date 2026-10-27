/* The method library, and the frozen runs that make it verifiable.
 *
 * A platform page, not a pack panel — and the distinction matters. The
 * `pack_kit.panels` contract exists to embed a LIBRARY'S OWN interface without
 * rewriting it: always-on-memory's graph UI, agent-slapsci's transcript. The
 * method library ships no interface; it is served by this platform's own routes.
 * Putting it through the entry-point contract would add an indirection and
 * nothing else. So it sits beside Workspace and Terminal, and `Packs.tsx` stays
 * untouched — the rule there is about a KIT's panels, which this is not.
 *
 * Two halves, and the second is why the page is worth having:
 *
 *   Méthodes — what exists, with its slots. Reading one gives the file
 *              VERBATIM, because a summarised procedure is a wrong procedure.
 *   Capsules — the frozen runs, and the button that replays one with an empty
 *              $HOME. This is where "a reader verifies by re-running instead of
 *              trusting" stops being a sentence in a document.
 *
 * Browsing is a consultation; capitalising is an action on a session and lives
 * beside the composer. Do not grow a "create a method" button here: it would be
 * a second path to the same object, and only one of them goes through the
 * review.
 */

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../auth";

type MethodRow = {
  id: string;
  version: string;
  qualified: string;
  title: string;
  requires: string[];
  uses: string[];
  validated_by: string | null;
  validated_on: string | null;
  capsule: string | null;
  slots: Record<string, string>;
  path: string;
};

type Library = {
  root: string;
  methods: MethodRow[];
  broken: { path: string; reason: string }[];
  unresolved_uses: { method: string; needs: string }[];
};

type CapsuleRow = {
  capsule_id: string;
  created_at?: string;
  intent?: string;
  machine?: string;
  job_id?: string | null;
  run_id?: string | null;
  replayable?: boolean;
  external_references?: string[];
  notes?: string[];
  inputs?: number;
  results?: number;
  broken?: string;
};

type PlanSlot = {
  kind: string;
  value: unknown;
  how: string;
  because: string;
  rule: string;
  witness: Record<string, unknown> | null;
  //: What the run that established the method was given for this slot. Offered
  //: as a starting point, and labelled as the reference case's — never as a
  //: default that arrived from nowhere.
  reference?: unknown;
};

type Plan = {
  method: string;
  executable: boolean;
  deterministic: boolean;
  reference_case: string;
  reference_given: Record<string, unknown>;
  moved: string[];
  unsettled: string[];
  needs_a_pack: string[];
  slots: Record<string, PlanSlot>;
  rendered: { steps: { name: string; command: string }[] } | null;
  problem: string | null;
};

type ReplayOutcome = {
  reproduced: boolean;
  returncode: number | null;
  skipped: string | null;
  integrity: string[];
  comparisons: { path: string; status: string }[];
  report: string;
};

export function Methods() {
  const [half, setHalf] = useState<"methods" | "capsules">("methods");
  const [library, setLibrary] = useState<Library | null>(null);
  const [capsules, setCapsules] = useState<CapsuleRow[]>([]);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<MethodRow | null>(null);
  const [content, setContent] = useState<string | null>(null);
  const [replaying, setReplaying] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, ReplayOutcome>>({});
  const [error, setError] = useState<string | null>(null);

  // Running a method for a new case. `plan` is a separate call on purpose: it
  // resolves the slots and says what moved against the run that established the
  // method, and a person approves that before anything is submitted.
  const [plan, setPlan] = useState<Plan | null>(null);
  const [given, setGiven] = useState<Record<string, string>>({});
  const [runMachine, setRunMachine] = useState("");
  const [launched, setLaunched] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [lib, caps] = await Promise.all([
        apiFetch(`/methods?q=${encodeURIComponent(query)}`),
        apiFetch("/capsules"),
      ]);
      if (lib.ok) setLibrary((await lib.json()) as Library);
      if (caps.ok) setCapsules(((await caps.json()).capsules as CapsuleRow[]) ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, [query]);

  useEffect(() => {
    void load();
  }, [load]);

  async function open(row: MethodRow) {
    setSelected(row);
    setContent(null);
    setPlan(null);
    setGiven({});
    setLaunched(null);
    // The form opens on the REFERENCE CASE, not on empty fields. Those are the
    // values the run that established this method was given, and somebody
    // opening a method wants to see them: they are what the prose describes,
    // and starting from them is how one case becomes the next. Each field says
    // where its value comes from, and changing one drops the witnesses of the
    // derived slots — that part is not negotiable, it is what the kinds are for.
    const first = await refreshPlan(row, {});
    const prefill = Object.fromEntries(
      Object.entries(first?.reference_given ?? {})
        .filter(([name]) => first?.slots[name]?.kind === "given")
        .map(([name, value]) => [name, String(value)]),
    );
    if (Object.keys(prefill).length > 0) {
      setGiven(prefill);
      void refreshPlan(row, prefill);
    }
    const resp = await apiFetch(
      `/methods/${row.id}?version=${encodeURIComponent(row.version)}`,
    );
    // The file, byte for byte. Nothing here reformats it: what a person
    // corrected is what a reader must see.
    setContent(resp.ok ? ((await resp.json()).content as string) : "—");
  }

  const refreshPlan = useCallback(
    async (row: MethodRow, values: Record<string, string>): Promise<Plan | null> => {
      const resp = await apiFetch(
        `/methods/${row.id}/plan?version=${encodeURIComponent(row.version)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ given: values }),
        },
      );
      const body = resp.ok ? ((await resp.json()) as Plan) : null;
      setPlan(body);
      return body;
    },
    [],
  );

  function setSlot(row: MethodRow, name: string, value: string) {
    const next = { ...given, [name]: value };
    setGiven(next);
    void refreshPlan(row, next);
  }

  async function launch(row: MethodRow) {
    setLaunched(null);
    setError(null);
    const resp = await apiFetch(
      `/methods/${row.id}/instantiate?version=${encodeURIComponent(row.version)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ given, machine: runMachine || null }),
      },
    );
    const body = await resp.json();
    if (!resp.ok) {
      const detail = body?.detail;
      setError(
        typeof detail === "string" ? detail : (detail?.message ?? `HTTP ${resp.status}`),
      );
      return;
    }
    setLaunched(body.handle as string);
  }

  async function replay(capsuleId: string) {
    setReplaying(capsuleId);
    setError(null);
    try {
      const resp = await apiFetch(`/capsules/${capsuleId}/replay`, { method: "POST" });
      const body = await resp.json();
      if (!resp.ok) {
        setError(typeof body?.detail === "string" ? body.detail : `HTTP ${resp.status}`);
        return;
      }
      setOutcomes((o) => ({ ...o, [capsuleId]: body as ReplayOutcome }));
    } catch (err) {
      setError(String(err));
    } finally {
      setReplaying(null);
    }
  }

  return (
    <section className="methods-page">
      <div className="panel-title">Methods</div>

      <div className="methods-toolbar">
        <div className="methods-halves">
          <button
            className={`btn btn-ghost ${half === "methods" ? "is-active" : ""}`}
            onClick={() => setHalf("methods")}
          >
            Library
            {library && <span className="composer-tools-count">{library.methods.length}</span>}
          </button>
          <button
            className={`btn btn-ghost ${half === "capsules" ? "is-active" : ""}`}
            onClick={() => setHalf("capsules")}
          >
            Frozen runs
            <span className="composer-tools-count">{capsules.length}</span>
          </button>
        </div>
        {half === "methods" && (
          <input
            className="methods-search"
            value={query}
            placeholder="Filter — quantity, code, required pack"
            onChange={(e) => setQuery(e.target.value)}
          />
        )}
        <button className="btn btn-ghost" onClick={() => void load()}>
          Refresh
        </button>
      </div>

      {error && <div className="modal-error">{error}</div>}

      {half === "methods" && (
        <div className="methods-body">
          <div className="methods-list">
            {library?.methods.length === 0 && (
              <p className="method-hint">
                No method yet. A method comes from a successful session&nbsp;:
                the <strong>★ Capitalize</strong> button in the chat, then the review.
              </p>
            )}
            {library?.methods.map((m) => (
              <button
                key={m.qualified}
                className={`methods-row ${selected?.qualified === m.qualified ? "is-active" : ""}`}
                onClick={() => void open(m)}
              >
                <div className="methods-row-title">{m.title || m.id}</div>
                <div className="methods-row-meta">
                  <code>{m.qualified}</code>
                  {m.requires.map((p) => (
                    <span key={p} className="methods-pack">{p}</span>
                  ))}
                </div>
                <div className="methods-row-meta">
                  {Object.entries(m.slots).map(([name, kind]) => (
                    <span key={name} className={`slot-kind slot-${kind}`} title={name}>
                      {name}
                    </span>
                  ))}
                </div>
                <div className="methods-row-meta">
                  {/* The two facts that decide whether it can be trusted, and
                      their absence is the message. */}
                  {m.capsule ? (
                    <span className="methods-ok">capsule {m.capsule}</span>
                  ) : (
                    <span className="methods-warn">no capsule — an assertion</span>
                  )}
                  {m.validated_by ? (
                    <span className="methods-ok">validated by {m.validated_by}</span>
                  ) : (
                    <span className="methods-warn">not validated</span>
                  )}
                </div>
              </button>
            ))}

            {library && library.broken.length > 0 && (
              <div className="methods-broken">
                <h3>Files that are not methods</h3>
                {/* Reported, never hidden: hiding one answers "no such method"
                    for a method that exists and is broken. */}
                <ul>
                  {library.broken.map((b) => (
                    <li key={b.path}>
                      <code>{b.path}</code> — {b.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {library && library.unresolved_uses.length > 0 && (
              <div className="methods-broken">
                <h3>Missing dependencies</h3>
                <ul>
                  {library.unresolved_uses.map((u, i) => (
                    <li key={i}>
                      <code>{u.method}</code> appelle <code>{u.needs}</code>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          <div className="methods-detail">
            {content === null && selected && <div className="modal-loading">Lecture…</div>}

            {/* A method is a CLASS; what you replay is the capsule that
                established it. Offering the button here is what stops the
                question "why can't I replay this method" — the answer is that
                you replay its run, and here it is. */}
            {selected && (
              <div className="methods-verify">
                {selected.capsule ? (
                  <>
                    <span>
                      Established by the frozen run <code>{selected.capsule}</code>.
                      Replaying it is verifying this method instead of trusting it.
                    </span>
                    <button
                      className="btn btn-ghost btn-inline"
                      disabled={replaying !== null}
                      onClick={() => void replay(selected.capsule as string)}
                    >
                      {replaying === selected.capsule ? "Rejeu…" : "Rejouer"}
                    </button>
                  </>
                ) : (
                  <span className="methods-warn">
                    No frozen run establishes it — so there is nothing to replay.
                    A method is a procedure&nbsp;; what gets replayed is the
                    capsule of the run that produced it. Attach one by
                    republishing a version from <strong>★ Capitalize</strong>.
                  </span>
                )}
              </div>
            )}
            {selected?.capsule && outcomes[selected.capsule] && (
              <div
                className={
                  outcomes[selected.capsule].reproduced
                    ? "capsule-reproduced"
                    : "capsule-failed"
                }
              >
                {outcomes[selected.capsule].reproduced
                  ? "REPRODUCED — every recorded result came back identical"
                  : `NON REPRODUIT (sortie ${outcomes[selected.capsule].returncode})`}
                <ul>
                  {outcomes[selected.capsule].comparisons.map((cmp, i) => (
                    <li key={i} className={`cmp-${cmp.status}`}>
                      {cmp.status} · {cmp.path.split("/").pop()}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Running it for another case. The slots are the whole point: a
                `derived` one is NOT pre-filled once a given has moved, because
                the value the originating run used followed its own case, and
                reusing it produces a number rather than an error. */}
            {selected && plan && plan.executable && (
              <section className="methods-run">
                <h3>Run for another case</h3>
                <p className="method-hint">
                  {plan.deterministic
                    ? "No derived slot: this method runs without a model. What you launch here is a “ground truth” run."
                    : "This method has derived slots. Fill them in yourself — the run then stays “ground truth” — or let the owning pack decide (not wired yet)."}
                  {plan.reference_case && (
                    <> Reference&nbsp;: <code>{plan.reference_case}</code>.</>
                  )}
                </p>

                <table className="methods-slots">
                  <tbody>
                    {Object.entries(plan.slots).map(([name, slot]) => (
                      <tr key={name} className={slot.how ? "" : "is-open"}>
                        <td>
                          <code>{name}</code>
                          <span className={`slot-kind slot-${slot.kind}`}>
                            {slot.kind}
                          </span>
                        </td>
                        <td>
                          {slot.kind === "fixed" ? (
                            <span className="method-because">
                              {String(slot.value)} — frozen
                            </span>
                          ) : (
                            <input
                              className="methods-search"
                              value={
                                given[name] ??
                                (slot.how && slot.how !== "typed"
                                  ? String(slot.value ?? "")
                                  : "")
                              }
                              placeholder={
                                slot.kind === "derived"
                                  ? "to decide"
                                  : slot.reference != null
                                    ? String(slot.reference)
                                    : "to provide"
                              }
                              onChange={(e) => setSlot(selected, name, e.target.value)}
                            />
                          )}
                          {/* Where the value in the field comes from. A form
                              that pre-fills without saying so is a form whose
                              user re-runs the reference case believing they
                              described their own. */}
                          {slot.kind === "given" && slot.reference != null && (
                            <div className="method-because">
                              {given[name] === String(slot.reference)
                                ? "reference case value — replace it with yours"
                                : `the reference run used ${String(slot.reference)}`}
                            </div>
                          )}
                          {slot.kind === "derived" && (
                            <div className="method-because">
                              {slot.rule}
                              {slot.witness && (
                                <>
                                  {" "}— the original run used{" "}
                                  <code>{String(slot.witness.value)}</code>
                                  {slot.witness.for ? ` pour ${String(slot.witness.for)}` : ""}.
                                  {" "}It is not a default value.
                                </>
                              )}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {plan.moved.length > 0 && (
                  <p className="methods-warn">
                    {plan.moved.join(", ")} {plan.moved.length > 1 ? "have" : "has"}{" "}
                    changed compared with the reference run — the witnesses of the
                    derived slots no longer hold.
                  </p>
                )}

                <label className="method-hint">
                  Machine (empty = the one you mounted)
                  <input
                    className="methods-search"
                    value={runMachine}
                    placeholder="default"
                    onChange={(e) => setRunMachine(e.target.value)}
                  />
                </label>

                {plan.rendered && (
                  <pre className="methods-file">
                    {plan.rendered.steps
                      .map((st) => `# ${st.name}\n${st.command}`)
                      .join("\n")}
                  </pre>
                )}
                {plan.problem && <div className="modal-error">{plan.problem}</div>}

                <button
                  className="btn btn-primary"
                  disabled={plan.unsettled.length > 0}
                  onClick={() => void launch(selected)}
                >
                  {plan.unsettled.length > 0
                    ? `${plan.unsettled.length} slot(s) to fill in`
                    : "Run"}
                </button>
                {launched && (
                  <div className="method-done">
                    Submitted&nbsp;: <code>{launched}</code>. Freeze it from
                    the <strong>Frozen runs</strong> tab to make it a citable
                    capsule.
                  </div>
                )}
              </section>
            )}

            {content !== null && <pre className="methods-file">{content}</pre>}
            {!selected && (
              <p className="method-hint">
                Choose a method. The file is shown as it is — a summarised
                procedure is a wrong procedure.
              </p>
            )}
          </div>
        </div>
      )}

      {half === "capsules" && (
        <div className="methods-capsules">
          {capsules.length === 0 && (
            <p className="method-hint">
              No frozen run. Freezing brings back a job's run directory and
              turns it into a capsule&nbsp;: that is what makes a method
              verifiable instead of merely believed.
            </p>
          )}
          {capsules.map((c) => {
            const outcome = outcomes[c.capsule_id];
            return (
              <div key={c.capsule_id} className="capsule-card">
                <div className="capsule-head">
                  <code>{c.capsule_id}</code>
                  {c.machine && <span className="method-because"> · {c.machine}</span>}
                  {c.created_at && (
                    <span className="method-because"> · {c.created_at.slice(0, 16)}</span>
                  )}
                  <button
                    className="btn btn-ghost btn-inline"
                    disabled={replaying !== null}
                    onClick={() => void replay(c.capsule_id)}
                    title="Replay with an empty $HOME and a rebuilt environment, then compare the recorded results."
                  >
                    {replaying === c.capsule_id ? "Replaying…" : "Replay"}
                  </button>
                </div>
                {c.intent && <div className="capsule-intent">{c.intent}</div>}
                <div className="method-because">
                  {c.inputs ?? 0} input(s) · {c.results ?? 0} result(s)
                  {c.job_id ? ` · job ${c.job_id}` : ""}
                </div>
                {c.replayable === false && (
                  <div className="methods-warn">
                    Declared incomplete
                    {c.external_references && c.external_references.length > 0 && (
                      <> — missing&nbsp;: {c.external_references.join(" ; ")}</>
                    )}
                  </div>
                )}
                {c.notes?.map((n, i) => (
                  <div key={i} className="method-because">{n}</div>
                ))}
                {outcome && (
                  <div
                    className={outcome.reproduced ? "capsule-reproduced" : "capsule-failed"}
                  >
                    {/* The exit code is deliberately not the verdict: a job
                        reaching for a file the capsule never carried replays
                        with returncode 0 and a wrong result. */}
                    {outcome.reproduced
                      ? "REPRODUCED — every recorded result came back identical"
                      : `NOT REPRODUCED (exit ${outcome.returncode}) — the exit code is not the verdict, the results are`}
                    <ul>
                      {outcome.comparisons.map((cmp, i) => (
                        <li key={i} className={`cmp-${cmp.status}`}>
                          {cmp.status} · {cmp.path.split("/").pop()}
                        </li>
                      ))}
                    </ul>
                    {outcome.skipped && <div>{outcome.skipped}</div>}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

export default Methods;
