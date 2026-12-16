import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../auth";

/** Behind a thin server: which daemon holds this user's link, and the one
 *  waiting for the user's decision.
 *
 *  A daemon no longer takes the link just by connecting last
 *  (documentation/security/architecture.md, R11): another installation waits
 *  until the user accepts it here. And the daemon that IS connected is shown,
 *  host and address, so that one the user does not recognise is something they
 *  can see rather than something that happened. */

type Daemon = { host: string; address: string; since: string; installation: string };
type Status = {
  connected: boolean;
  daemon: Daemon | null;
  waiting: Daemon | null;
  events: { at: string; what: string }[];
};

function when(iso: string): string {
  return new Date(iso).toLocaleString();
}

export function DaemonStatus() {
  const [status, setStatus] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await apiFetch("/daemon/status");
      if (r.ok) setStatus(await r.json());
    } catch {
      /* the header's backend badge already says the server is gone */
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [load]);

  async function decide(action: "approve" | "refuse") {
    setBusy(true);
    setError(null);
    try {
      const r = await apiFetch(`/daemon/${action}`, { method: "POST" });
      if (!r.ok) setError((await r.json()).detail ?? `HTTP ${r.status}`);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
      load();
    }
  }

  if (!status) return null;
  const history = status.events.map((e) => `${when(e.at)} — ${e.what}`).join("\n");
  const d = status.daemon;

  return (
    <>
      <div className="status-badge" title={history || "no event yet"}>
        <span className={`status-dot ${d ? "online" : "offline"}`} />
        <span>
          {d ? `daemon: ${d.host} · ${d.address} · since ${when(d.since)}` : "daemon not connected"}
        </span>
      </div>
      {status.waiting && (
        <div className="daemon-banner" role="alert">
          <div>
            <strong>Another daemon asks to serve your account:</strong>{" "}
            {status.waiting.host} ({status.waiting.address}), since {when(status.waiting.since)}.
            {d ? ` Accepting it disconnects the daemon on ${d.host} (${d.address}).` : ""}
            <div className="daemon-banner-hint">
              Not yours? Refuse it: someone holds your daemon's sign-in. Then end your
              daemon's sessions in your account page (that is what revokes it), and sign your
              own daemon in again: <code>exanum-daemon logout</code>, then{" "}
              <code>exanum-daemon login</code>.
            </div>
            {error && <div className="daemon-banner-error">{error}</div>}
          </div>
          <div className="daemon-banner-actions">
            <button className="btn btn-primary" disabled={busy} onClick={() => decide("approve")}>
              Accept
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => decide("refuse")}>
              Refuse
            </button>
          </div>
        </div>
      )}
    </>
  );
}
