import { useEffect, useRef, useState } from "react";
import { marked } from "marked";
import { getToken } from "../auth";

type Message = { role: "user" | "assistant"; content: string };

marked.setOptions({ gfm: true, breaks: true });

function renderMarkdown(text: string): string {
  return marked.parse(text, { async: false }) as string;
}

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  function autosize(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 180) + "px";
  }

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    setBusy(true);
    setInput("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";

    setMessages((m) => [
      ...m,
      { role: "user", content: text },
      { role: "assistant", content: "" },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const token = await getToken();
      const resp = await fetch("/api/chat/stream", {
        method: "POST",
        signal: controller.signal,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
          Accept: "text/event-stream",
        },
        body: JSON.stringify({ session_id: sessionId, message: text }),
      });

      if (!resp.ok || !resp.body) {
        appendToLastAssistant(`\n\n**Erreur HTTP ${resp.status}** : ${await resp.text()}`);
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let idx: number;
        while ((idx = buffer.indexOf("\n\n")) !== -1) {
          const frame = buffer.slice(0, idx);
          buffer = buffer.slice(idx + 2);
          handleFrame(frame);
        }
      }
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        appendToLastAssistant(`\n\n*erreur : ${String(err)}*`);
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  function handleFrame(frame: string) {
    for (const line of frame.split("\n")) {
      if (!line.startsWith("data: ")) continue;
      let evt: { type: string; [k: string]: unknown };
      try {
        evt = JSON.parse(line.slice(6));
      } catch {
        continue;
      }
      if (evt.type === "meta") {
        if (typeof evt.session_id === "string") setSessionId(evt.session_id);
      } else if (evt.type === "chunk") {
        appendToLastAssistant(String(evt.text ?? ""));
      } else if (evt.type === "error") {
        appendToLastAssistant(`\n\n**Erreur serveur** : ${String(evt.message)}`);
      }
    }
  }

  function appendToLastAssistant(text: string) {
    setMessages((m) => {
      const copy = m.slice();
      for (let i = copy.length - 1; i >= 0; i--) {
        if (copy[i].role === "assistant") {
          copy[i] = { ...copy[i], content: copy[i].content + text };
          return copy;
        }
      }
      return [...copy, { role: "assistant", content: text }];
    });
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  const isEmpty = messages.length === 0;
  const lastIdx = messages.length - 1;

  return (
    <section className="chat-panel">
      <div className="panel-title">Chat assistant</div>
      <div className="chat-scroll" ref={scrollRef}>
        {isEmpty ? (
          <div className="chat-empty">
            <div className="hint">BigDFT · Slapsci</div>
            <div className="title">Bonjour — que cherches-tu à calculer ?</div>
            <div>
              Décris une tâche en langage naturel. L'assistant connaît ton environnement
              HPC et peut générer des scripts PyBigDFT / SLURM.
            </div>
          </div>
        ) : (
          messages.map((msg, i) => {
            const streaming = busy && i === lastIdx && msg.role === "assistant";
            return (
              <div key={i} className={`bubble-row ${msg.role}`}>
                {msg.role === "assistant" && <div className="avatar assistant">BD</div>}
                <div className={`bubble ${msg.role} ${streaming ? "streaming" : ""}`}>
                  {msg.role === "assistant" ? (
                    <div
                      className="md"
                      dangerouslySetInnerHTML={{
                        __html: msg.content ? renderMarkdown(msg.content) : "",
                      }}
                    />
                  ) : (
                    msg.content
                  )}
                </div>
                {msg.role === "user" && <div className="avatar user">U</div>}
              </div>
            );
          })
        )}
      </div>

      <div className="chat-composer">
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
          <button className="btn btn-primary" onClick={send} disabled={busy || !input.trim()}>
            {busy ? (
              <>
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <rect x="6" y="6" width="12" height="12" />
                </svg>
                En cours
              </>
            ) : (
              <>
                Envoyer
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <line x1="5" y1="12" x2="19" y2="12" />
                  <polyline points="12 5 19 12 12 19" />
                </svg>
              </>
            )}
          </button>
        </div>
        <div className="composer-hint">
          {sessionId ? `session ${sessionId}` : "prêt"}
        </div>
      </div>
    </section>
  );
}
