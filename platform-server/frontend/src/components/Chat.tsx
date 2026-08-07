/* The chat panel: composer here, rendering delegated to agent-slapsci's own
 * transcript (see Transcript.tsx).
 *
 * This file used to interpret the stream itself — accumulate text into bubbles,
 * open a card on tool_call_start, close it on tool_call_end. It no longer does,
 * and the reason is not tidiness: that reading only covered the four event types
 * the backend used to translate, and dropped everything else. The renderer
 * shipped with agent-slapsci handles thinking, approvals, choices, notices and
 * per-agent threads, and it is the same code the desktop GUI draws with — so a
 * tool call looks the same in both, without either being kept in step by hand.
 *
 * What is left here is what belongs to this platform: the composer, the tool
 * catalogue, the session, and cancelling a turn.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, getToken } from "../auth";
import { ToolsModal, countActiveTools } from "./ToolsModal";
import Transcript, { type TranscriptHandle } from "./Transcript";

function autosize(el: HTMLTextAreaElement) {
  el.style.height = "auto";
  el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
}

export function Chat() {
  const [input, setInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const transcriptRef = useRef<TranscriptHandle | null>(null);

  const [toolsModalOpen, setToolsModalOpen] = useState(false);
  const [activeToolsCount, setActiveToolsCount] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const t = await getToken();
      if (!cancelled) setToken(t);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        // `apiFetch` et non un `fetch` nu : il attend que le backend écoute.
        // Au démarrage de la pile cet appel partait avant lui, échouait, et le
        // compteur restait vide alors que des outils étaient bien actifs — le
        // badge ne se remplissait qu'en ouvrant la fenêtre des outils.
        const resp = await apiFetch("/me/tools");
        if (!resp.ok || cancelled) return;
        setActiveToolsCount(countActiveTools(await resp.json()));
      } catch {
        /* the badge is decoration; its absence is not an error */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const onTranscriptReady = useCallback((handle: TranscriptHandle) => {
    transcriptRef.current = handle;
  }, []);

  /** Every event goes to the renderer untouched; only `meta` is ours to read. */
  function handleFrame(frame: string) {
    for (const line of frame.split("\n")) {
      if (!line.startsWith("data: ")) continue;
      let evt: { type: string; [k: string]: unknown };
      try {
        evt = JSON.parse(line.slice(6));
      } catch {
        continue;
      }
      if (evt.type === "meta" && typeof evt.session_id === "string") {
        setSessionId(evt.session_id);
      }
      transcriptRef.current?.push(evt);
    }
  }

  async function send() {
    const text = input.trim();
    if (!text || busy) return;

    setBusy(true);
    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const t = await getToken();
      const resp = await fetch("/api/chat/stream", {
        method: "POST",
        signal: controller.signal,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${t}`,
          Accept: "text/event-stream",
        },
        body: JSON.stringify({ session_id: sessionId, message: text }),
      });

      if (!resp.ok || !resp.body) {
        transcriptRef.current?.push({
          type: "error",
          error: `HTTP ${resp.status}: ${await resp.text()}`,
        });
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let idx: number;
        while ((idx = buffer.indexOf("\n\n")) !== -1) {
          handleFrame(buffer.slice(0, idx));
          buffer = buffer.slice(idx + 2);
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        transcriptRef.current?.push({ type: "error", error: String(err) });
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send();
    }
  }

  return (
    <section className="chat-panel">
      <div className="panel-title">Chat assistant</div>

      <div className="chat-scroll">
        {token && (
          <Transcript
            token={token}
            sessionId={sessionId ?? undefined}
            theme="light"
            onReady={onTranscriptReady}
          />
        )}
      </div>

      <div className="chat-composer">
        <div className="composer-tools-bar">
          <button
            className="btn btn-ghost composer-tools-btn"
            onClick={() => setToolsModalOpen(true)}
            title="Gérer les outils disponibles dans le chat"
          >
            <span className="composer-tools-plus">+</span> Outils
            {activeToolsCount !== null && (
              <span className="composer-tools-count">{activeToolsCount}</span>
            )}
          </button>
        </div>
        <div className="composer-box">
          <textarea
            ref={textareaRef}
            value={input}
            rows={1}
            placeholder="Décris ta tâche — Entrée pour envoyer, Shift+Entrée pour un saut de ligne"
            onChange={(e) => {
              setInput(e.target.value);
              autosize(e.target);
            }}
            onKeyDown={onKeyDown}
            disabled={busy}
          />
          <button
            className="btn btn-primary"
            onClick={() => void send()}
            disabled={busy || !input.trim()}
          >
            {busy ? "En cours" : "Envoyer"}
          </button>
        </div>
        <div className="composer-hint">{sessionId ? `session ${sessionId}` : "prêt"}</div>
      </div>

      <ToolsModal
        open={toolsModalOpen}
        onClose={() => setToolsModalOpen(false)}
        onActiveCountChange={setActiveToolsCount}
      />
    </section>
  );
}
