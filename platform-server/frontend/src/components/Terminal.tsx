import { useEffect, useMemo, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { getToken } from "../auth";
import { useSession } from "../session";
import { WebPane } from "./WebPane";

type TargetId = string;

export type PtyTarget = {
  id: TargetId;
  kind: "pty";
  label: string;
  ptyUrl: string;
  isShell: boolean;
  sidecarName: string | null;  // null for the main shell
};

type WebTarget = {
  id: TargetId;
  kind: "web";
  label: string;
  webUrl: string;
  sidecarName: string;
};

type NativeTarget = {
  id: TargetId;
  kind: "native";
  label: string;
  sidecarName: string;
};

type TabTarget = PtyTarget | WebTarget | NativeTarget;

export function Terminal() {
  const {
    session,
    sidecars,
    catalog,
    loading,
    error,
    detachTerminal,
    launchNative,
    startSidecar,
  } = useSession();
  // Starting a generic environment. `catalog` was fetched into the session
  // context and read by nobody, so Python, Alpine and JupyterLab were
  // unreachable from the interface — and a generic container is where a plain
  // Python job runs. It belongs here rather than on the Packs page: it wraps no
  // code, has no ontology and no memory, and the reason you want one is a
  // shell. Mounting it also DECLARES IT AS THE DEFAULT MACHINE, which is what
  // makes the head agent able to run anything at all.
  const [starting, setStarting] = useState<string | null>(null);
  const [startErr, setStartErr] = useState<string | null>(null);
  const [detachErr, setDetachErr] = useState<string | null>(null);

  const targets: TabTarget[] = useMemo(() => {
    const out: TabTarget[] = [];
    if (session) {
      out.push({
        id: "shell",
        kind: "pty",
        label: "shell",
        ptyUrl: session.pty_ws_url,
        isShell: true,
        sidecarName: null,
      });
      for (const s of sidecars) {
        // Skip sidecars that aren't ready yet (apptainer pull in progress)
        // or that failed — opening a PTY/web target against them would just
        // 409/404 from the gateway. Tabs reappear once the chip flips to
        // "running". Capability `native` emits no tab: the window is already
        // on the user's desktop.
        if (s.status !== "running") continue;
        const tabCaps = s.capabilities.filter(
          (c) => c === "terminal" || c === "web" || c === "native",
        );
        const needSuffix = tabCaps.length > 1;
        for (const cap of tabCaps) {
          const label = needSuffix ? `${s.sidecar_name} · ${cap}` : s.sidecar_name;
          if (cap === "web" && s.web_proxy_url) {
            out.push({
              id: `sidecar:${s.sidecar_name}:web`,
              kind: "web",
              label,
              webUrl: s.web_proxy_url,
              sidecarName: s.sidecar_name,
            });
          } else if (cap === "terminal" && s.pty_ws_url) {
            out.push({
              id: `sidecar:${s.sidecar_name}:terminal`,
              kind: "pty",
              label,
              ptyUrl: s.pty_ws_url,
              isShell: false,
              sidecarName: s.sidecar_name,
            });
          } else if (cap === "native") {
            out.push({
              id: `sidecar:${s.sidecar_name}:native`,
              kind: "native",
              label,
              sidecarName: s.sidecar_name,
            });
          }
        }
      }
    }
    return out;
  }, [session, sidecars]);

  const [active, setActive] = useState<TargetId>("shell");

  // If the active target disappears (sidecar stopped), fall back to shell.
  useEffect(() => {
    if (!targets.find((t) => t.id === active)) setActive("shell");
  }, [targets, active]);

  async function onDetach(t: TabTarget) {
    setDetachErr(null);
    if (t.kind === "web") {
      try {
        const token = await getToken();
        const sep = t.webUrl.includes("?") ? "&" : "?";
        const url = `${t.webUrl}${sep}bigdft_token=${encodeURIComponent(token)}`;
        const w = window.open(url, "_blank", "popup=yes,width=1200,height=800");
        if (!w) setDetachErr("window blocked — allow pop-ups for this site");
      } catch (e) {
        setDetachErr(String(e));
      }
      return;
    }
    if (t.kind === "native") {
      try {
        await launchNative(t.sidecarName);
      } catch (e) {
        setDetachErr(String(e));
      }
      return;
    }
    try {
      await detachTerminal(t.sidecarName);
    } catch (e) {
      setDetachErr(String(e));
    }
  }

  if (loading) {
    return (
      <>
        <div className="panel-title">Terminal</div>
        <section className="terminal-panel">
          <div className="terminal-empty">starting the session…</div>
        </section>
      </>
    );
  }
  if (error || !session) {
    return (
      <>
        <div className="panel-title">Terminal</div>
        <div className="alert error">{error ?? "no active session"}</div>
      </>
    );
  }

  return (
    <>
      <div className="panel-title">Terminal</div>
      <section className="terminal-panel">
        <div className="terminal-card">
          <div className="terminal-bar">
            <span className="dots">
              <span className="red" />
              <span className="amber" />
              <span className="green" />
            </span>
            <div className="term-tabs">
              {targets.map((t) => {
                const isActive = active === t.id;
                const tip =
                  t.kind === "web"
                    ? "open in a dedicated browser window"
                    : t.kind === "native"
                      ? "restart the X11 window on your desktop"
                      : "open in a native terminal on the desktop";
                return (
                  <div
                    key={t.id}
                    className={`term-tab-wrap ${isActive ? "active" : ""}`}
                  >
                    <button
                      className={`term-tab ${isActive ? "active" : ""}`}
                      onClick={() => setActive(t.id)}
                    >
                      {t.label}
                    </button>
                    <button
                      className="term-tab-detach"
                      onClick={() => onDetach(t)}
                      title={tip}
                      aria-label={`detach ${t.label}`}
                    >
                      ↗
                    </button>
                  </div>
                );
              })}
            </div>
            <span className="spacer" />
            {detachErr && (
              <span className="detach-error" title={detachErr}>
                detach failed — {detachErr.slice(0, 60)}
                {detachErr.length > 60 ? "…" : ""}
              </span>
            )}
            <span className="session-id">session · {session.session_id}</span>
          </div>

          <div className="env-bar">
            <span className="env-label" title="A generic environment wraps no code: no ontology, no memory, no pack. Starting it declares it as the default machine.">
              Environnements
            </span>
            {catalog
              .filter((spec) => !sidecars.some((s) => s.sidecar_name === spec.name))
              .map((spec) => (
                <button
                  key={spec.name}
                  className="btn btn-ghost btn-inline"
                  disabled={starting !== null}
                  title={`${spec.image} — ${spec.description}`}
                  onClick={() => {
                    setStarting(spec.name);
                    setStartErr(null);
                    startSidecar(spec.name)
                      .catch((e) => setStartErr(String(e)))
                      .finally(() => setStarting(null));
                  }}
                >
                  {starting === spec.name ? "starting…" : `+ ${spec.display_name}`}
                </button>
              ))}
            {startErr && (
              <span className="detach-error" title={startErr}>
                {startErr.slice(0, 80)}
              </span>
            )}
          </div>
          <div className="terminal-hosts">
            {targets.map((t) => {
              if (t.kind === "web") {
                return (
                  <WebPane
                    key={t.id}
                    webUrl={t.webUrl}
                    label={t.label}
                    visible={t.id === active}
                  />
                );
              }
              if (t.kind === "native") {
                return (
                  <NativePane
                    key={t.id}
                    sidecarName={t.sidecarName}
                    visible={t.id === active}
                  />
                );
              }
              return (
                <PtyPane
                  key={t.id}
                  target={t}
                  visible={t.id === active}
                />
              );
            })}
          </div>
        </div>
      </section>
    </>
  );
}

function NativePane({
  sidecarName,
  visible,
}: {
  sidecarName: string;
  visible: boolean;
}) {
  const { launchNative } = useSession();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [lastLaunchedAt, setLastLaunchedAt] = useState<number | null>(null);

  async function relaunch() {
    setErr(null);
    setBusy(true);
    try {
      await launchNative(sidecarName);
      setLastLaunchedAt(Date.now());
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="native-pane"
      style={{ display: visible ? "flex" : "none" }}
    >
      <div className="native-pane-card">
        <div className="native-pane-title">Native X11 window</div>
        <p>
          The window appears <strong>on your desktop</strong>, not in the
          browser. Closing the window does not stop the sidecar — restart it at
          any time.
        </p>
        <div className="native-pane-hint">
          <p>
            Nothing shows? Most often, your X server refuses the
            container's connection (which often runs as <code>root</code>).
            In a host terminal, run <strong>one</strong> of these:
          </p>
          <pre><code>xhost +SI:localuser:root   # local root only (recommended)</code></pre>
          <pre><code>xhost +local:              # any local client (more permissive)</code></pre>
          <p>
            Then <strong>▶ Restart the window</strong>. (Valid for your session; redo it at the next login.)
          </p>
        </div>
        <div className="native-pane-actions">
          <button
            className="native-pane-btn"
            onClick={relaunch}
            disabled={busy}
          >
            {busy ? "launching…" : "▶ Restart the window"}
          </button>
          {lastLaunchedAt && !busy && !err && (
            <span className="native-pane-ok">
              launched at {new Date(lastLaunchedAt).toLocaleTimeString()}
            </span>
          )}
        </div>
        {err && <div className="alert error">{err}</div>}
      </div>
    </div>
  );
}

export function PtyPane({ target, visible }: { target: PtyTarget; visible: boolean }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<XTerm | null>(null);
  const fitRef = useRef<FitAddon | null>(null);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let disposed = false;
    let ro: ResizeObserver | null = null;

    (async () => {
      const token = await getToken();
      if (disposed) return;

      const term = new XTerm({
        fontSize: 13,
        fontFamily:
          "'DM Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
        // Mêmes teintes que --dark-bg / --dark-text / --accent : xterm peint son
        // propre canevas, il ne voit pas les variables CSS.
        theme: {
          background: "#1a1715",
          foreground: "#e8ddd0",
          cursor: "#c4785a",
          selectionBackground: "rgba(196,120,90,0.35)",
        },
        cursorBlink: true,
        scrollback: 5000,
      });
      const fit = new FitAddon();
      term.loadAddon(fit);
      term.open(hostRef.current!);
      fit.fit();
      termRef.current = term;
      fitRef.current = fit;

      ws = new WebSocket(
        `${socketUrl(target.ptyUrl)}?token=${encodeURIComponent(token)}`,
      );
      ws.binaryType = "arraybuffer";
      ws.onopen = () => {
        ws!.send(
          JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }),
        );
      };
      ws.onmessage = (ev) => {
        if (typeof ev.data === "string") term.write(ev.data);
        else term.write(new Uint8Array(ev.data));
      };
      ws.onclose = () => {
        term.write("\r\n\x1b[31m[session ended]\x1b[0m\r\n");
      };

      term.onData((d) => {
        if (ws!.readyState === WebSocket.OPEN) ws!.send(d);
      });
      term.onResize(({ cols, rows }) => {
        if (ws!.readyState === WebSocket.OPEN) {
          ws!.send(JSON.stringify({ type: "resize", cols, rows }));
        }
      });

      ro = new ResizeObserver(() => fit.fit());
      ro.observe(hostRef.current!);
    })();

    return () => {
      disposed = true;
      ro?.disconnect();
      ws?.close();
      termRef.current?.dispose();
      termRef.current = null;
      fitRef.current = null;
    };
  }, [target.ptyUrl]);

  // Re-fit when the pane becomes visible (xterm doesn't layout while hidden).
  useEffect(() => {
    if (visible) {
      requestAnimationFrame(() => fitRef.current?.fit());
    }
  }, [visible]);

  return (
    <div
      ref={hostRef}
      className="terminal-host"
      style={{ display: visible ? "block" : "none" }}
    />
  );
}


/** A terminal's socket address. On a single host the backend gives the
 *  gateway's own `ws://…`; behind the thin server it gives a path on the page's
 *  origin (`/api/pty/…`), which the server's relay carries to the daemon. */
function socketUrl(url: string): string {
  if (!url.startsWith("/")) return url;
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}${url}`;
}
