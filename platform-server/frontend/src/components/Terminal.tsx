import { useEffect, useMemo, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { getToken } from "../auth";
import { useSession } from "../session";
import { WebPane } from "./WebPane";

type TargetId = string;

type PtyTarget = {
  id: TargetId;
  kind: "pty";
  label: string;
  ptyUrl: string;
  isShell: boolean;
};

type WebTarget = {
  id: TargetId;
  kind: "web";
  label: string;
  webUrl: string;
};

type TabTarget = PtyTarget | WebTarget;

export function Terminal() {
  const { session, sidecars, loading, error } = useSession();

  const targets: TabTarget[] = useMemo(() => {
    const out: TabTarget[] = [];
    if (session) {
      out.push({
        id: "shell",
        kind: "pty",
        label: "shell",
        ptyUrl: session.pty_ws_url,
        isShell: true,
      });
      for (const s of sidecars) {
        // Skip sidecars that aren't ready yet (apptainer pull in progress)
        // or that failed — opening a PTY/web target against them would just
        // 409/404 from the gateway. The tab reappears once the chip flips
        // to "running".
        if (s.status !== "running") continue;
        if (s.type === "web" && s.web_proxy_url) {
          out.push({
            id: `sidecar:${s.sidecar_name}`,
            kind: "web",
            label: s.sidecar_name,
            webUrl: s.web_proxy_url,
          });
        } else {
          out.push({
            id: `sidecar:${s.sidecar_name}`,
            kind: "pty",
            label: s.sidecar_name,
            ptyUrl: s.pty_ws_url,
            isShell: false,
          });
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

  if (loading) {
    return (
      <>
        <div className="panel-title">Terminal</div>
        <section className="terminal-panel">
          <div className="terminal-empty">démarrage de la session…</div>
        </section>
      </>
    );
  }
  if (error || !session) {
    return (
      <>
        <div className="panel-title">Terminal</div>
        <div className="alert error">{error ?? "pas de session active"}</div>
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
              {targets.map((t) => (
                <button
                  key={t.id}
                  className={`term-tab ${active === t.id ? "active" : ""}`}
                  onClick={() => setActive(t.id)}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <span className="spacer" />
            <span className="session-id">session · {session.session_id}</span>
          </div>
          <div className="terminal-hosts">
            {targets.map((t) =>
              t.kind === "web" ? (
                <WebPane
                  key={t.id}
                  webUrl={t.webUrl}
                  label={t.label}
                  visible={t.id === active}
                />
              ) : (
                <PtyPane
                  key={t.id}
                  target={t}
                  visible={t.id === active}
                />
              ),
            )}
          </div>
        </div>
      </section>
    </>
  );
}

function PtyPane({ target, visible }: { target: PtyTarget; visible: boolean }) {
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
        theme: {
          background: "#0b0d12",
          foreground: "#e6e6e6",
          cursor: "#2563eb",
          selectionBackground: "rgba(37,99,235,0.35)",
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
        `${target.ptyUrl}?token=${encodeURIComponent(token)}`,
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
        term.write("\r\n\x1b[31m[session terminée]\x1b[0m\r\n");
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
