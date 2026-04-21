import { useEffect, useRef } from "react";
import { Terminal as XTerm } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { apiFetch, getToken } from "../auth";

export function Terminal() {
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let term: XTerm | null = null;
    let ws: WebSocket | null = null;
    let disposed = false;

    (async () => {
      const resp = await apiFetch("/sessions", { method: "POST" });
      if (!resp.ok) {
        hostRef.current!.innerText = `Impossible de créer la session : ${await resp.text()}`;
        return;
      }
      const info = await resp.json();
      const token = await getToken();

      if (disposed) return;

      term = new XTerm({
        fontSize: 13,
        fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
        theme: { background: "#000000" },
        cursorBlink: true,
      });
      const fit = new FitAddon();
      term.loadAddon(fit);
      term.open(hostRef.current!);
      fit.fit();

      ws = new WebSocket(`${info.pty_ws_url}?token=${encodeURIComponent(token)}`);
      ws.binaryType = "arraybuffer";

      ws.onopen = () => {
        ws!.send(JSON.stringify({ type: "resize", cols: term!.cols, rows: term!.rows }));
      };
      ws.onmessage = (ev) => {
        if (typeof ev.data === "string") term!.write(ev.data);
        else term!.write(new Uint8Array(ev.data));
      };
      ws.onclose = () => term!.write("\r\n\x1b[31m[session terminée]\x1b[0m\r\n");

      term.onData((d) => ws!.readyState === WebSocket.OPEN && ws!.send(d));
      term.onResize(({ cols, rows }) =>
        ws!.readyState === WebSocket.OPEN &&
        ws!.send(JSON.stringify({ type: "resize", cols, rows })),
      );

      const ro = new ResizeObserver(() => fit.fit());
      ro.observe(hostRef.current!);
    })();

    return () => {
      disposed = true;
      ws?.close();
      term?.dispose();
    };
  }, []);

  return <div ref={hostRef} className="terminal-host" />;
}
