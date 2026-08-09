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
  capsule?: string | null;
  available_capsules?: Capsule[];
};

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
  given: "fourni par l'utilisateur à l'instanciation",
  derived:
    "re-décidé à l'instanciation par le pack propriétaire. Le témoin est ce qu'a utilisé le run d'origine — jamais une valeur par défaut.",
  fixed: "vérifié une fois et gelé. En changer un fait une nouvelle version.",
};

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
          <h2>Capitaliser cette session</h2>
          <button className="modal-close" onClick={onClose} aria-label="Fermer">
            ×
          </button>
        </div>

        {/* What this dialog is for, in one sentence, before anything else. The
            gesture was unreadable when it opened on a YAML editor. */}
        <p className="method-lede">
          Transformer ce que vous venez de faire en <strong>méthode</strong>&nbsp;:
          une procédure réutilisable pour un autre système, que vous relisez et
          signez avant qu'elle entre dans la bibliothèque.
        </p>

        <ol className="method-steps">
          <li className={step === 1 ? "is-current" : step > 1 ? "is-done" : ""}>
            <span>1</span> L'agent rédige un brouillon
          </li>
          <li className={step === 2 ? "is-current" : step > 2 ? "is-done" : ""}>
            <span>2</span> Vous le corrigez
          </li>
          <li className={step === 3 ? "is-current" : ""}>
            <span>3</span> Vous le validez
          </li>
        </ol>

        <div className="modal-body">
          {error && <div className="modal-error">{error}</div>}
          {done && (
            <div className="method-done">
              Publiée&nbsp;: <code>{done}</code>. Vous en êtes le validateur —
              elle est visible dans l'onglet <strong>Méthodes</strong>.
            </div>
          )}

          {/* ── Step 1 ─────────────────────────────────────────────── */}
          {step === 1 && (
            <section className="method-stage">
              <p>
                L'agent va relire cette session — reconstruite depuis sa
                provenance, pas depuis la conversation en cours — et en tirer un
                brouillon. <strong>Cela se passe ici, dans sa propre session</strong>&nbsp;:
                votre conversation n'est pas touchée.
              </p>
              <button
                className="btn btn-primary"
                disabled={distilling}
                onClick={() => void distil()}
              >
                {distilling ? "Rédaction…" : draft?.found ? "Refaire le brouillon" : "Rédiger le brouillon"}
              </button>
              {draft?.found && !distilling && (
                <button className="btn btn-ghost" onClick={() => setStep(2)}>
                  Reprendre le brouillon existant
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
                  Aucun brouillon pour l'instant. Revenez à l'étape&nbsp;1.
                </div>
              )}
              {draft?.parsed === false && (
                <div className="modal-error">
                  Le brouillon n'est pas une méthode&nbsp;: {draft.reason}.
                  Corrigez-le ci-dessous.
                </div>
              )}

              {draft?.neighbours && draft.neighbours.length > 0 && (
                <div className="method-neighbours">
                  <h3>Avant tout&nbsp;: ceci existe déjà</h3>
                  <p className="method-hint">
                    Enrichir une méthode existante la rend plus fiable. En créer
                    une quasi-identique rend la bibliothèque illisible. Si l'une
                    de celles-ci fait le même travail, reprenez son
                    identifiant ci-dessous plutôt que d'en publier une nouvelle.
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

              {draft?.slots && Object.keys(draft.slots).length > 0 && (
                <div className="method-slots">
                  <h3>Les points de décision</h3>
                  <p className="method-hint">
                    C'est ce qu'il faut relire. Un créneau{" "}
                    <span className="slot-kind slot-derived">derived</span> doit
                    porter <em>la règle</em> et le pack qui la décide — pas le
                    nombre de ce run. Si vous voyez un nombre déguisé en règle,
                    corrigez-le&nbsp;: c'est lui qui donnera un résultat faux et
                    plausible sur le système suivant.
                  </p>
                  <table>
                    <tbody>
                      {Object.entries(draft.slots).map(([name, slot]) => (
                        <tr key={name}>
                          <td><code>{name}</code></td>
                          <td>
                            <span className={`slot-kind slot-${slot.kind}`}>
                              {slot.kind}
                            </span>
                          </td>
                          <td className="method-because">{KIND_HELP[slot.kind] ?? ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {problems.length > 0 && (
                <div className="method-problems">
                  <h3>
                    {blockingCount > 0
                      ? "À corriger avant publication"
                      : "Signalé — n'empêche pas de publier"}
                  </h3>
                  <ul>
                    {problems.map((p, i) => (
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
                        Comparer à la version précédente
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
              <h3>Geler le run qui l'établit</h3>
              {/* Leading with the freeze rather than with a dropdown, because
                  freezing afterwards is not the same thing: a run frozen later
                  may come from another session, after something changed, and
                  the method would point at a run that did not produce it. That
                  is why the list below is the runs OF THIS SESSION. */}
              <p>
                Une méthode sans run gelé est une <strong>affirmation</strong>.
                Avec, elle est reproductible&nbsp;: un lecteur la vérifie en la
                rejouant, et c'est aussi son test quand l'image du conteneur
                changera.
              </p>
              <p className="method-hint">
                Le gel doit se faire <strong>maintenant</strong>, pas plus tard.
                Un run gelé après coup peut venir d'une autre session, après que
                quelque chose a changé — la méthode pointerait alors vers un run
                qui ne l'a pas produite. Les runs proposés sont ceux de cette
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
                    ? "Tous les runs de cette session sont gelés — celui qui établit la méthode est à choisir ci-dessous."
                    : jobs.length > 0
                      ? `Cette session n'a soumis aucun run. Les ${jobs.length} runs connus viennent d'autres sessions : vous pouvez en attacher un ci-dessous, mais il n'a probablement pas produit cette méthode.`
                      : "Aucun run n'a jamais été soumis — la méthode sera publiée sans capsule, et le restera."}
                </p>
              )}

              {draft?.available_capsules && draft.available_capsules.length > 0 && (
                <>
                  <h3>Attaché</h3>
                  <select
                    className="method-capsule-select"
                    value={capsule}
                    onChange={(e) => setCapsule(e.target.value)}
                  >
                    <option value="">— aucune —</option>
                    {draft.available_capsules.map((c) => (
                      <option key={c.capsule_id} value={c.capsule_id}>
                        {c.this_session ? "✓ cette session · " : "⚠ autre session · "}
                        {c.capsule_id}
                        {c.machine ? ` · ${c.machine}` : ""}
                        {c.replayable === false ? " · incomplète" : ""}
                      </option>
                    ))}
                  </select>
                  {chosen && chosen.this_session === false && (
                    <p className="methods-warn">
                      Cette capsule vient d'une autre session. Elle n'a
                      probablement pas produit cette méthode&nbsp;— vérifiez
                      avant de publier.
                    </p>
                  )}
                </>
              )}

              {capsule && inputs.length > 0 && (
                <>
                  <h3>Ce que la méthode emporte</h3>
                  <p className="method-hint">
                    Repris de la capsule&nbsp;: les octets qui ont réellement
                    tourné, et non ce que votre espace de travail contient
                    maintenant.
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
                    Décocher <strong>change ce qui s'exécute</strong>. Si une
                    commande nomme le fichier, la publication sera refusée —
                    rien ne le mettrait dans le répertoire d'exécution.
                  </p>

                  <h3>Ce qui accompagne, pour le lecteur</h3>
                  <p className="method-hint">
                    Un README, une note sur la physique, un script de tracé.
                    Chemins dans votre espace de travail, un par ligne. Ces
                    fichiers <strong>ne changent rien à l'exécution</strong>&nbsp;:
                    ils ne sont jamais mis dans le répertoire du run.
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
                En publiant, <strong>vous signez</strong>&nbsp;: votre nom et la
                date entrent dans le fichier. C'est le seul moment où un humain
                valide une méthode.
              </p>
            </section>
          )}
        </div>

        <div className="modal-footer">
          <span className="modal-hint">
            {step === 2 && blockingCount > 0
              ? "Des erreurs empêchent la publication."
              : step === 2
                ? "Relisez surtout les créneaux derived."
                : ""}
          </span>
          <div className="method-actions">
            <button className="btn btn-ghost" onClick={onClose}>
              Fermer
            </button>
            {step > 1 && (
              <button className="btn btn-ghost" onClick={() => setStep((s) => (s - 1) as 1 | 2)}>
                Retour
              </button>
            )}
            {step === 2 && (
              <button
                className="btn btn-primary"
                disabled={!draft?.found || blockingCount > 0}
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
                title="Remplacer la version existante. À n'utiliser que si personne ne l'a citée."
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
