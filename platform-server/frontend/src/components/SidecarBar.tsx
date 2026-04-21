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
          return (
            <div
              key={spec.name}
              className={`sidecar-chip ${active ? "running" : ""}`}
              title={`${spec.description}\n${spec.image}`}
            >
              <span className="sidecar-name">{spec.display_name}</span>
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
