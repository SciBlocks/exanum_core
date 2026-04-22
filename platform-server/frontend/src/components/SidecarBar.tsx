import { useState } from "react";
import { useSession } from "../session";

export function SidecarBar() {
  const { catalog, sidecars, startSidecar, stopSidecar } = useSession();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const running = new Map(sidecars.map((s) => [s.sidecar_name, s]));

  async function onStart(name: string) {
    setErr(null);
    setBusy(name);
    try {
      await startSidecar(name);
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(null);
    }
  }

  async function onStop(name: string) {
    setErr(null);
    setBusy(name);
    try {
      await stopSidecar(name);
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="sidecar-bar">
      <div className="sidecar-bar-label">Sidecars</div>
      <div className="sidecar-list">
        {catalog.map((spec) => {
          const active = running.get(spec.name);
          const isBusy = busy === spec.name;
          const status = active?.status;
          const chipStateClass = active
            ? status === "pulling"
              ? "running pulling"
              : status === "failed"
                ? "running failed"
                : "running"
            : "";
          const title =
            status === "pulling"
              ? `${spec.description}\n${spec.image}\n(téléchargement en cours…)`
              : status === "failed"
                ? `${spec.description}\n${spec.image}\n(échec — voir logs docker-ctrl)`
                : `${spec.description}\n${spec.image}`;
          return (
            <div
              key={spec.name}
              className={`sidecar-chip ${chipStateClass}`}
              title={title}
            >
              <span className="sidecar-name">{spec.display_name}</span>
              {status === "pulling" && (
                <span className="sidecar-status">pulling…</span>
              )}
              {status === "failed" && (
                <span className="sidecar-status">échec</span>
              )}
              {active ? (
                <button
                  className="chip-btn stop"
                  onClick={() => onStop(spec.name)}
                  disabled={isBusy}
                >
                  {isBusy ? "…" : "arrêter"}
                </button>
              ) : (
                <button
                  className="chip-btn start"
                  onClick={() => onStart(spec.name)}
                  disabled={isBusy}
                >
                  {isBusy ? "…" : "lancer"}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {err && <div className="alert error" style={{ margin: 0 }}>{err}</div>}
    </div>
  );
}
