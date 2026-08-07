/* The conversation panel: agent-slapsci's own transcript renderer, hosted.
 *
 * `public/transcript/` holds transcript.js, transcript.css and index.html copied
 * VERBATIM from agent_slapsci/gui/transcript. They are not forked and must not
 * be edited here — the desktop GUI renders from the same three files, and a
 * change made on one side only is how two UIs start disagreeing about what a
 * tool call looks like.
 *
 * The file was written for this. It resolves its host object from whatever
 * embedder it finds — Qt through QWebChannel, Android through an injected
 * global, or a browser that calls `window.transcript.setHost(obj)`. We are the
 * third case, and it needs no modification at all.
 *
 * An iframe rather than React-rendered DOM, for two reasons: transcript.js owns
 * its document and would fight React over it, and transcript.css is 500 lines
 * that would otherwise leak into the rest of the app.
 */

import { useEffect, useRef, useState } from "react";

type Host = {
  approve: (requestId: string, action: string, feedback: string) => void;
  choose: (requestId: string, valuesJson: string, cancelled: boolean) => void;
  openPath: (path: string) => void;
  ready: () => void;
};

type TranscriptApi = {
  push: (event: unknown) => void;
  reset: () => void;
  setTheme: (name: string) => void;
  setTools: (tools: { name: string; decision: string }[]) => void;
  setWorkdir: (path: string) => void;
  setHost: (host: Host) => void;
};

export type TranscriptHandle = {
  push: (event: unknown) => void;
  reset: () => void;
};

type Props = {
  token: string;
  sessionId?: string;
  theme?: "dark" | "light";
  onOpenPath?: (path: string) => void;
  onReady?: (handle: TranscriptHandle) => void;
};

export default function Transcript({
  token,
  sessionId,
  theme = "dark",
  onOpenPath,
  onReady,
}: Props) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [loaded, setLoaded] = useState(false);

  /* The renderer's API lives in the iframe's window. Same origin, so no
     postMessage dance is needed — but it only exists once the document has
     run its script, hence the load event. */
  const api = (): TranscriptApi | null =>
    (frameRef.current?.contentWindow as unknown as { transcript?: TranscriptApi })
      ?.transcript ?? null;

  useEffect(() => {
    if (!loaded) return;
    const transcript = api();
    if (!transcript) return;

    const post = async (path: string, body: unknown) => {
      try {
        await fetch(path, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify(body),
        });
      } catch (err) {
        // The dialog is already retired on the page; failing loudly in the
        // console beats a silent no-op the user reads as "accepted".
        console.error(`transcript host: ${path} failed`, err);
      }
    };

    transcript.setHost({
      approve: (requestId, action, feedback) =>
        void post("/chat/approve", {
          session_id: sessionId,
          request_id: requestId,
          action,
          feedback,
        }),
      choose: (requestId, valuesJson, cancelled) =>
        void post("/chat/choose", {
          session_id: sessionId,
          request_id: requestId,
          // The renderer serialises its values because QWebChannel cannot marshal
          // a list of strings; over HTTP we simply parse them back.
          values: JSON.parse(valuesJson || "[]"),
          cancelled,
        }),
      openPath: (path) => onOpenPath?.(path),
      ready: () => {
        transcript.setTheme(theme);
        onReady?.({
          push: (event) => transcript.push(event),
          reset: () => transcript.reset(),
        });
      },
    });
  }, [loaded, token, sessionId, theme, onOpenPath, onReady]);

  useEffect(() => {
    if (loaded) api()?.setTheme(theme);
  }, [loaded, theme]);

  /* Le thème clair du transcript est un papier froid, « deliberately not cream »
     — écrit pour la GUI de bureau, pas pour cette page. On le rechauffe depuis
     l'hôte, sans toucher aux trois fichiers copiés : même origine, donc une
     feuille de style ajoutée à leur document suffit, et `setTheme` reste la
     seule chose que l'on pilote chez eux.
     Si un jour amont renomme ses variables, cette surcharge ne s'applique plus
     et le panneau retombe sur son papier froid — dégradé, jamais cassé. */
  useEffect(() => {
    if (!loaded || theme !== "light") return;
    const doc = frameRef.current?.contentDocument;
    if (!doc) return;
    const style = doc.createElement("style");
    style.dataset.host = "asterion-palette";
    style.textContent = `:root[data-theme="light"] {
      --bg: #f5ede0;
      --surface: #ffffff;
      --surface-2: #faf7f2;
      --line: #e8ddd0;
      --rail: #dccdba;
      --text: #2c2420;
      --prose: #2c2420;
      --dim: #6e6157;
      --faint: #94836f;
      --you: #9c5942;
      --consequence: #b4463a;
      --consequence-soft: rgba(180, 70, 58, 0.09);
      --ok: #5f7f55;
      --warn: #9d6c33;
      --add: #5f7f55;
      --del: #b4463a;
    }`;
    doc.head.appendChild(style);
    return () => style.remove();
  }, [loaded, theme]);

  return (
    <iframe
      ref={frameRef}
      title="Conversation"
      src="/transcript/index.html"
      onLoad={() => setLoaded(true)}
      style={{ width: "100%", height: "100%", border: "none", display: "block" }}
    />
  );
}
