import { useEffect, useRef, useState } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { apiFetch, getToken } from "../auth";

export function Terminal() {
  const hostRef = useRef<HTMLDivElement>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [status, setStatus] = useState<string>("démarrage…");

  useEffect(() => {
    let term: XTerm | null = null;
    let ws: WebSocket | null = null;
    let disposed = false;
    let ro: ResizeObserver | null = null;

    (async () => {
      const resp = await apiFetch("/sessions", { method: "POST" });
      if (!resp.ok) {
        setStatus(`échec création session : ${await resp.text()}`);
        return;
      }
      const info = await resp.json();
      if (disposed) return;

      setSessionId(info.session_id);
      setStatus(`container ${info.container_name}`);

      const token = await getToken();
      if (disposed) return;

      term = new XTerm({
        fontSize: 13,
        fontFamily:
          "'DM Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
        theme: {
          background: "#0b0d12",
          foreground: "#e6e6e6",
          cursor: "#2563eb",
          selectionBackground: "rgba(37,99,235,0.35)",
          black: "#1e1c1a",
          brightBlack: "#5f6775",
          blue: "#4b8bf4",
          brightBlue: "#8ab6ff",
        },
        cursorBlink: true,
        scrollback: 5000,
      });
      const fit = new FitAddon();
      term.loadAddon(fit);
      term.open(hostRef.current!);
      fit.fit();

      ws = new WebSocket(
        `${info.pty_ws_url}?token=${encodeURIComponent(token)}`,
      );
      ws.binaryType = "arraybuffer";

      ws.onopen = () => {
        ws!.send(
          JSON.stringify({ type: "resize", cols: term!.cols, rows: term!.rows }),
        );
      };
      ws.onmessage = (ev) => {
        if (typeof ev.data === "string") term!.write(ev.data);
        else term!.write(new Uint8Array(ev.data));
      };
      ws.onclose = () => {
        term!.write("\r\n\x1b[31m[session terminée]\x1b[0m\r\n");
        setStatus("session terminée");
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
      term?.dispose();
    };
  }, []);

  return (
    <>
      <div className="panel-title">Terminal Claude Code</div>
      <section className="terminal-panel">
        <div className="terminal-card">
          <div className="terminal-bar">
            <span className="dots">
              <span className="red" />
              <span className="amber" />
              <span className="green" />
            </span>
            <span>{status}</span>
            <span className="spacer" />
            {sessionId && <span className="session-id">session · {sessionId}</span>}
          </div>
          <div ref={hostRef} className="terminal-host" />
        </div>
      </section>
    </>
  );
}
