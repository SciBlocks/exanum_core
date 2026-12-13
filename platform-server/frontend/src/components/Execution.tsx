/* Where calculations run: the user's execution targets, and the jobs sent there.
 *
 * A target is a HAPS server and the account that submits to it. This page is
 * the user's control over WHERE: agents read the targets (`run_applications`)
 * and never write them, so there is no other way to add one, to set its key or
 * to change the default. A control an agent could overrule would be decoration.
 *
 * The API key is written here and never read back: the backend answers with
 * `has_key`, not the key. The form forgets it as soon as it is saved. Behind
 * the relay (thin-server.md §7) there is no form: a key typed into this page
 * would cross the server, so the page shows the command that sets it on the
 * machine running the daemon, and the daemon refuses a key sent over HTTP.
 *
 * The jobs list is the registry the backend collects from — what the agents
 * submitted, where, and whether the outputs came home before their buffers
 * expired. It is a read; cancelling is a tool of the agent that submitted.
 */

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../auth";

type TargetRow = {
  name: string;
  ebservice_url: string;
  ebuffer_url: string;
  publisher: string;
  instance: string;
  username: string;
  has_key: boolean;
  /** Behind the relay: what to type on the daemon's machine to set the key. */
  key_command?: string;
};

type Targets = {
  default: string | null;
  key_entry?: { mode: "form" | "local"; command?: string };
  targets: TargetRow[];
};

type AppRow = {
  name: string;
  mime_type: string;
  arguments: string[];
  inputs: string[];
  outputs: string[];
  served: boolean;
};

type JobRow = {
  handle: string;
  target: string;
  application: string;
  argv: string[];
  status: string;
  transport_detail: string;
  results: Record<string, string>;
  submitted_at: string;
  collected: boolean;
  collection_error: string | null;
  outputs: number;
};

const EMPTY = {
  name: "", ebservice_url: "", ebuffer_url: "", publisher: "", instance: "", username: "",
  output_reserve_mb: "",
};

async function readError(resp: Response): Promise<string> {
  try {
    const body = await resp.json();
    return typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    return `${resp.status} ${resp.statusText}`;
  }
}

export function Execution() {
  const [data, setData] = useState<Targets>({ default: null, targets: [] });
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [apps, setApps] = useState<Record<string, AppRow[] | string>>({});

  const load = useCallback(async () => {
    const [t, j] = await Promise.all([apiFetch("/execution/targets"), apiFetch("/execution/jobs")]);
    if (t.ok) setData(await t.json());
    else setError(await readError(t));
    if (j.ok) setJobs((await j.json()).jobs);
  }, []);

  useEffect(() => {
    load();
    // The collector brings outputs home in the background: refresh the list.
    const timer = window.setInterval(load, 10000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function call(path: string, method: string, body?: unknown) {
    setError(null);
    const resp = await apiFetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!resp.ok) {
      setError(await readError(resp));
      return false;
    }
    setData(await resp.json());
    return true;
  }

  async function addTarget(e: React.FormEvent) {
    e.preventDefault();
    // An empty field is a default, not a value: "" is no number of megabytes.
    const declared = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""));
    if (await call(`/execution/targets/${encodeURIComponent(form.name)}`, "PUT", declared)) {
      setForm(EMPTY);
    }
  }

  async function saveKey(name: string) {
    const key = keys[name];
    if (!key) return;
    if (await call(`/execution/targets/${encodeURIComponent(name)}/key`, "PUT", { api_key: key })) {
      setKeys((k) => ({ ...k, [name]: "" }));
    }
  }

  async function check(name: string) {
    setApps((a) => ({ ...a, [name]: "…" }));
    const resp = await apiFetch(`/execution/targets/${encodeURIComponent(name)}/applications`);
    if (resp.ok) {
      const body = await resp.json();
      setApps((a) => ({ ...a, [name]: body.applications as AppRow[] }));
    } else {
      const reason = await readError(resp);
      setApps((a) => ({ ...a, [name]: reason }));
    }
  }

  return (
    <div className="methods-page">
      <div className="panel-title">Execution targets</div>
      <p className="execution-lede">
        Where your calculations run. A target is a HAPS server and your API key on it;
        the agents run published applications on your <strong>default</strong> target and
        cannot choose another. A runtime on your own machine makes a calculation local,
        one on a cluster makes it remote.
      </p>
      {error && <div className="modal-error execution-error">{error}</div>}

      <div className="methods-capsules">
        {data.targets.length === 0 && (
          <p className="methods-ok">No target yet: nothing can run until you declare one.</p>
        )}
        {data.targets.map((t) => {
          const listed = apps[t.name];
          return (
            <div className="capsule-card" key={t.name}>
              <div className="capsule-head">
                <label className="execution-default">
                  <input
                    type="radio"
                    name="execution-default"
                    checked={data.default === t.name}
                    onChange={() => call("/execution/default", "PUT", { name: t.name })}
                  />
                  <strong>{t.name}</strong>
                </label>
                {data.default === t.name && <span className="methods-pack">default</span>}
                <span className={t.has_key ? "methods-ok" : "methods-warn"}>
                  {t.has_key ? "key set" : "no key — nothing can run"}
                </span>
                <button className="btn btn-ghost btn-inline" onClick={() => check(t.name)}
                        disabled={!t.has_key}>
                  Check
                </button>
                <button className="btn btn-ghost btn-inline execution-delete"
                        onClick={() => call(`/execution/targets/${encodeURIComponent(t.name)}`, "DELETE")}>
                  Remove
                </button>
              </div>
              <div className="methods-row-meta">
                <span>{t.ebservice_url}</span>
                {t.publisher && <span>applications by {t.publisher}</span>}
                {t.instance && <span>instance {t.instance}</span>}
                {t.username && <span>password login as {t.username}</span>}
              </div>
              {t.key_command ? (
                <div className="execution-key-local">
                  {t.has_key ? "Key set on your machine. To replace it, run there:"
                             : "No key yet. On the machine running your daemon, run:"}
                  <code>{t.key_command}</code>
                </div>
              ) : (
              <div className="execution-key">
                <input
                  className="methods-search"
                  type="password"
                  autoComplete="off"
                  placeholder={t.username ? "password" : t.has_key ? "replace the API key" : "API key"}
                  value={keys[t.name] ?? ""}
                  onChange={(e) => setKeys((k) => ({ ...k, [t.name]: e.target.value }))}
                />
                <button className="btn btn-primary" onClick={() => saveKey(t.name)}
                        disabled={!keys[t.name]}>
                  Save
                </button>
              </div>
              )}
              {typeof listed === "string" && listed !== "" && (
                <div className={listed === "…" ? "methods-ok" : "methods-warn"}>{listed}</div>
              )}
              {Array.isArray(listed) && (
                <ul className="execution-apps">
                  {listed.length === 0 && <li className="methods-ok">No application published for you.</li>}
                  {listed.map((a) => (
                    <li key={a.mime_type}>
                      <strong>{a.name}</strong> <span className="methods-ok">{a.mime_type}</span>{" "}
                      <span className={a.served ? "methods-ok" : "methods-warn"}>
                        {a.served ? "served" : "no runtime serves it"}
                      </span>
                      <div className="methods-row-meta">
                        arguments {a.arguments.join(", ") || "—"} · inputs {a.inputs.join(", ") || "—"} ·
                        outputs {a.outputs.join(", ") || "—"}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}

        <form className="capsule-card execution-form" onSubmit={addTarget}>
          <strong>Declare a target</strong>
          {(
            [
              ["name", "name (lower case, e.g. laptop, cluster)"],
              ["ebservice_url", "ebservice URL, e.g. https://…/api/v1"],
              ["ebuffer_url", "ebuffer URL"],
              ["publisher", "publisher email (optional: only their applications)"],
              ["instance", "runtime instance (optional)"],
              // A server that logs in by account rather than API key: the
              // password is then what goes in the key field below.
              ["username", "username (optional: password login instead of an API key)"],
              // Reserved for each job's outputs before anyone knows their size;
              // a server may cap a buffer below the default (1024).
              ["output_reserve_mb", "output buffer in MB (optional, default 1024)"],
            ] as const
          ).map(([field, placeholder]) => (
            <input
              key={field}
              className="methods-search"
              placeholder={placeholder}
              value={form[field]}
              onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}
            />
          ))}
          <button className="btn btn-primary" type="submit"
                  disabled={!form.name || !form.ebservice_url || !form.ebuffer_url}>
            Add target
          </button>
        </form>
      </div>

      <div className="panel-title">Jobs</div>
      <div className="methods-capsules">
        {jobs.length === 0 && <p className="methods-ok">No job yet.</p>}
        {jobs.map((j) => (
          <div className="capsule-card" key={j.handle}>
            <div className="capsule-head">
              <strong>{j.application}</strong>
              <span className="methods-pack">{j.target}</span>
              <span className={j.status === "failed" || j.collection_error ? "methods-warn" : "methods-ok"}>
                {j.collection_error ? "outputs lost" : j.status}
                {j.status === "completed" && !j.collection_error && (j.collected ? " · collected" : " · collecting")}
              </span>
            </div>
            <div className="methods-row-meta">
              <span>{j.handle}</span>
              <span>{new Date(j.submitted_at).toLocaleString()}</span>
              <span>argv {j.argv.join(" ")}</span>
              {Object.entries(j.results).map(([k, v]) => (
                <span key={k}>{k}={v}</span>
              ))}
              {j.collected && <span>{j.outputs} file(s) written back</span>}
            </div>
            {(j.collection_error || (j.status === "failed" && j.transport_detail)) && (
              <div className="methods-warn">{j.collection_error || j.transport_detail}</div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
