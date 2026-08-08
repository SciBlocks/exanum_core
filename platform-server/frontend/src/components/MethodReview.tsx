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

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "../auth";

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
};

type Job = {
  handle: string;
  machine?: string;
  label?: string;
  submitted?: string;
  frozen?: boolean;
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
  onClose,
  onPromoted,
}: {
  open: boolean;
  onClose: () => void;
  onPromoted?: (name: string) => void;
}) {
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
  const [freezing, setFreezing] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await apiFetch("/methods/promotion/draft");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const body = (await resp.json()) as Draft;
      setDraft(body);
      if (body.found && body.content !== undefined) setContent(body.content);
      setProblems(body.problems ?? []);
      setCapsule(body.capsule ?? "");

      // The runs that could still be frozen. Offered here rather than in a
      // modal of their own: this is the moment somebody is already deciding
      // which run the draft describes.
      const list = await apiFetch("/capsules/jobs");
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
  }, []);

  useEffect(() => {
    if (open) {
      setDone(null);
      void load();
    }
  }, [open, load]);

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
      setCapsule(body.capsule_id as string);
      await load();
    } catch (err) {
      setError(String(err));
    } finally {
      setFreezing(null);
    }
  }

  async function promote(overwrite: boolean) {
    setLoading(true);
    setError(null);
    try {
      const resp = await apiFetch("/methods/promotion/promote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, overwrite, capsule: capsule || null }),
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

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal method-review" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Capitaliser une méthode</h2>
          <button className="modal-close" onClick={onClose} aria-label="Fermer">
            ×
          </button>
        </div>

        <div className="modal-body">
          {loading && <div className="modal-loading">Chargement…</div>}
          {error && <div className="modal-error">{error}</div>}

          {done && (
            <div className="method-done">
              Écrit dans la bibliothèque&nbsp;: <code>{done}</code>. Vous en êtes
              le validateur.
            </div>
          )}

          {!loading && draft && !draft.found && (
            <div className="method-empty">
              <p>
                Aucun brouillon. Demandez d'abord à l'agent de distiller la
                session&nbsp;: le bouton <strong>Capitaliser</strong> envoie la
                consigne dans la conversation, et l'agent écrit{" "}
                <code>method_draft.md</code> dans votre espace de travail.
              </p>
              <button className="btn btn-ghost" onClick={() => void load()}>
                Rechercher le brouillon
              </button>
            </div>
          )}

          {draft?.found && draft.parsed === false && (
            <div className="modal-error">
              Le brouillon n'est pas une méthode&nbsp;: {draft.reason}. Corrigez-le
              ci-dessous — le format est décrit dans <code>methods/template.md</code>.
            </div>
          )}

          {/* Before the editor, on purpose: the most frequent correct outcome of
              this screen is not creating a method. */}
          {draft?.neighbours && draft.neighbours.length > 0 && (
            <section className="method-neighbours">
              <h3>Ce qui couvre déjà ce terrain</h3>
              <p className="method-hint">
                Avant d'en créer une nouvelle&nbsp;: enrichir une méthode
                existante d'un cas de référence la rend plus fiable, alors qu'une
                quarantaine de fichiers presque identiques rend la bibliothèque
                illisible.
              </p>
              <ul>
                {draft.neighbours.map((n) => (
                  <li key={n.qualified}>
                    <code>{n.qualified}</code> {n.title && <>— {n.title}</>}
                    <span className="method-because"> {n.because.join(" ; ")}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {draft?.found && (
            <section className="method-capsule">
              <h3>Le run gelé</h3>
              <p className="method-hint">
                Sans capsule de référence, cette méthode est une affirmation.
                Avec, elle est reproductible&nbsp;: un lecteur la vérifie en la
                rejouant au lieu de vous croire — et c'est aussi son test de
                non-régression.
              </p>
              {draft.available_capsules && draft.available_capsules.length > 0 ? (
                <select
                  className="method-capsule-select"
                  value={capsule}
                  onChange={(e) => setCapsule(e.target.value)}
                >
                  <option value="">— aucune —</option>
                  {draft.available_capsules.map((c) => (
                    <option key={c.capsule_id} value={c.capsule_id}>
                      {c.capsule_id}
                      {c.machine ? ` · ${c.machine}` : ""}
                      {c.replayable === false ? " · incomplète" : ""}
                      {c.intent ? ` — ${c.intent.slice(0, 60)}` : ""}
                    </option>
                  ))}
                </select>
              ) : (
                <p className="method-because">
                  Aucun run gelé pour l'instant.
                </p>
              )}

              {jobs.filter((j) => !j.frozen).length > 0 && (
                <div className="method-jobs">
                  <p className="method-hint">
                    Runs soumis et pas encore gelés — geler rapatrie le
                    répertoire d'exécution et en fait une capsule&nbsp;:
                  </p>
                  <ul>
                    {jobs
                      .filter((j) => !j.frozen)
                      .map((j) => (
                        <li key={j.handle}>
                          <code>{j.handle}</code>
                          {j.machine && <span className="method-because"> · {j.machine}</span>}
                          {j.label && <span className="method-because"> · {j.label.slice(0, 50)}</span>}
                          <button
                            className="btn btn-ghost btn-inline"
                            disabled={freezing !== null}
                            onClick={() => void freeze(j.handle)}
                          >
                            {freezing === j.handle ? "Gel…" : "Geler"}
                          </button>
                        </li>
                      ))}
                  </ul>
                </div>
              )}
            </section>
          )}

          {draft?.slots && Object.keys(draft.slots).length > 0 && (
            <section className="method-slots">
              <h3>Les créneaux</h3>
              <table>
                <tbody>
                  {Object.entries(draft.slots).map(([name, slot]) => (
                    <tr key={name}>
                      <td>
                        <code>{name}</code>
                      </td>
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
            </section>
          )}

          {problems.length > 0 && (
            <section className="method-problems">
              <h3>À corriger</h3>
              <ul>
                {problems.map((p, i) => (
                  <li key={i} className={`problem-${p.level}`}>
                    <strong>{p.level}</strong> <code>{p.where}</code> —{" "}
                    {p.message}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {draft?.found && (
            <section className="method-editor">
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
                rows={20}
              />
            </section>
          )}
        </div>

        <div className="modal-footer">
          <span className="modal-hint">
            {blocking.length > 0
              ? "Des erreurs bloquent l'entrée en bibliothèque."
              : "Les avertissements n'empêchent rien : un brouillon n'a ni capsule ni validateur."}
          </span>
          <div className="method-actions">
            <button className="btn btn-ghost" onClick={onClose}>
              Fermer
            </button>
            {draft?.already_exists && (
              <button
                className="btn btn-ghost"
                disabled={loading || !content.trim()}
                onClick={() => void promote(true)}
                title="Remplacer la version existante. À n'utiliser que si personne ne l'a citée."
              >
                Remplacer
              </button>
            )}
            <button
              className="btn btn-primary"
              disabled={loading || !content.trim() || blocking.length > 0}
              onClick={() => void promote(false)}
            >
              Valider et publier
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default MethodReview;
