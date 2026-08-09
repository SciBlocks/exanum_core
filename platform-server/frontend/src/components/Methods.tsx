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
      <div className="panel-title">Méthodes</div>

      <div className="methods-toolbar">
        <div className="methods-halves">
          <button
            className={`btn btn-ghost ${half === "methods" ? "is-active" : ""}`}
            onClick={() => setHalf("methods")}
          >
            Bibliothèque
            {library && <span className="composer-tools-count">{library.methods.length}</span>}
          </button>
          <button
            className={`btn btn-ghost ${half === "capsules" ? "is-active" : ""}`}
            onClick={() => setHalf("capsules")}
          >
            Runs gelés
            <span className="composer-tools-count">{capsules.length}</span>
          </button>
        </div>
        {half === "methods" && (
          <input
            className="methods-search"
            value={query}
            placeholder="Filtrer — quantité, code, pack requis"
            onChange={(e) => setQuery(e.target.value)}
          />
        )}
        <button className="btn btn-ghost" onClick={() => void load()}>
          Rafraîchir
        </button>
      </div>

      {error && <div className="modal-error">{error}</div>}

      {half === "methods" && (
        <div className="methods-body">
          <div className="methods-list">
            {library?.methods.length === 0 && (
              <p className="method-hint">
                Aucune méthode. Une méthode naît d'une session réussie&nbsp;:
                bouton <strong>★ Capitaliser</strong> dans le chat, puis la revue.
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
                    <span className="methods-warn">sans capsule — une affirmation</span>
                  )}
                  {m.validated_by ? (
                    <span className="methods-ok">validée par {m.validated_by}</span>
                  ) : (
                    <span className="methods-warn">non validée</span>
                  )}
                </div>
              </button>
            ))}

            {library && library.broken.length > 0 && (
              <div className="methods-broken">
                <h3>Fichiers qui ne sont pas des méthodes</h3>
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
                <h3>Dépendances introuvables</h3>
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
                      Établie par le run gelé <code>{selected.capsule}</code>.
                      Le rejouer, c'est vérifier cette méthode au lieu de la croire.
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
                    Aucun run gelé ne l'établit — il n'y a donc rien à rejouer.
                    Une méthode est une procédure&nbsp;; ce qui se rejoue est la
                    capsule du run qui l'a produite. Attachez-en une en
                    republiant une version depuis <strong>★ Capitaliser</strong>.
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
                  ? "REPRODUIT — chaque résultat enregistré est revenu identique"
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
                <h3>Lancer pour un autre cas</h3>
                <p className="method-hint">
                  {plan.deterministic
                    ? "Aucun créneau derived : cette méthode s'exécute sans modèle. Ce que vous lancez ici est un run « vérité »."
                    : "Cette méthode a des créneaux derived. Renseignez-les vous-même — le run reste alors « vérité » — ou laissez le pack propriétaire décider (pas encore câblé)."}
                  {plan.reference_case && (
                    <> Référence&nbsp;: <code>{plan.reference_case}</code>.</>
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
                              {String(slot.value)} — gelé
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
                                  ? "à décider"
                                  : slot.reference != null
                                    ? String(slot.reference)
                                    : "à fournir"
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
                                ? "valeur du cas de référence — remplacez-la par la vôtre"
                                : `le run de référence utilisait ${String(slot.reference)}`}
                            </div>
                          )}
                          {slot.kind === "derived" && (
                            <div className="method-because">
                              {slot.rule}
                              {slot.witness && (
                                <>
                                  {" "}— le run d'origine utilisait{" "}
                                  <code>{String(slot.witness.value)}</code>
                                  {slot.witness.for ? ` pour ${String(slot.witness.for)}` : ""}.
                                  {" "}Ce n'est pas une valeur par défaut.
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
                    {plan.moved.join(", ")} {plan.moved.length > 1 ? "ont" : "a"}{" "}
                    changé par rapport au run de référence — les témoins des
                    créneaux derived ne valent plus.
                  </p>
                )}

                <label className="method-hint">
                  Machine (vide = celle que vous avez montée)
                  <input
                    className="methods-search"
                    value={runMachine}
                    placeholder="par défaut"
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
                    ? `${plan.unsettled.length} créneau(x) à renseigner`
                    : "Lancer"}
                </button>
                {launched && (
                  <div className="method-done">
                    Soumis&nbsp;: <code>{launched}</code>. Gelez-le depuis
                    l'onglet <strong>Runs gelés</strong> pour en faire une
                    capsule citable.
                  </div>
                )}
              </section>
            )}

            {content !== null && <pre className="methods-file">{content}</pre>}
            {!selected && (
              <p className="method-hint">
                Choisissez une méthode. Le fichier s'affiche tel quel — une
                procédure résumée est une procédure fausse.
              </p>
            )}
          </div>
        </div>
      )}

      {half === "capsules" && (
        <div className="methods-capsules">
          {capsules.length === 0 && (
            <p className="method-hint">
              Aucun run gelé. Geler rapatrie le répertoire d'exécution d'un job et
              en fait une capsule&nbsp;: c'est ce qui rend une méthode
              vérifiable au lieu d'être crue.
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
                    title="Rejouer avec un $HOME vide et un environnement reconstruit, puis comparer les résultats enregistrés."
                  >
                    {replaying === c.capsule_id ? "Rejeu…" : "Rejouer"}
                  </button>
                </div>
                {c.intent && <div className="capsule-intent">{c.intent}</div>}
                <div className="method-because">
                  {c.inputs ?? 0} entrée(s) · {c.results ?? 0} résultat(s)
                  {c.job_id ? ` · job ${c.job_id}` : ""}
                </div>
                {c.replayable === false && (
                  <div className="methods-warn">
                    Se déclare incomplète
                    {c.external_references && c.external_references.length > 0 && (
                      <> — manque&nbsp;: {c.external_references.join(" ; ")}</>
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
                      ? "REPRODUIT — chaque résultat enregistré est revenu identique"
                      : `NON REPRODUIT (sortie ${outcome.returncode}) — ce n'est pas le code de sortie qui tranche, ce sont les résultats`}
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
