import { useEffect, useRef, useState } from "react";
import { marked } from "marked";
import { getToken } from "../auth";

type TextMessage = { kind: "message"; role: "user" | "assistant"; content: string };
type ToolCallItem = {
  kind: "tool_call";
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "success" | "error";
  durationMs?: number;
  resultPreview?: string;
  expanded?: boolean;
};
type ChatItem = TextMessage | ToolCallItem;

marked.setOptions({ gfm: true, breaks: true });

function renderMarkdown(text: string): string {
  return marked.parse(text, { async: false }) as string;
}

function formatArgs(args: Record<string, unknown>): string {
  const entries = Object.entries(args).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (entries.length === 0) return "(aucun argument)";
  return entries.map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
}

export function Chat() {
  const [items, setItems] = useState<ChatItem[]>([]);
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
  }, [items]);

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

    setItems((prev) => [...prev, { kind: "message", role: "user", content: text }]);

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
        appendAssistantChunk(`\n\n**Erreur HTTP ${resp.status}** : ${await resp.text()}`);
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
        appendAssistantChunk(`\n\n*erreur : ${String(err)}*`);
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
        appendAssistantChunk(String(evt.text ?? ""));
      } else if (evt.type === "tool_call_start") {
        pushToolCall({
          id: String(evt.id ?? ""),
          name: String(evt.name ?? "?"),
          args: (evt.args as Record<string, unknown>) ?? {},
        });
      } else if (evt.type === "tool_call_end") {
        updateToolCall(String(evt.id ?? ""), {
          status: evt.success ? "success" : "error",
          durationMs: typeof evt.duration_ms === "number" ? evt.duration_ms : undefined,
          resultPreview:
            typeof evt.result_preview === "string" ? evt.result_preview : undefined,
        });
      } else if (evt.type === "error") {
        appendAssistantChunk(`\n\n**Erreur serveur** : ${String(evt.message)}`);
      }
    }
  }

  function appendAssistantChunk(text: string) {
    setItems((prev) => {
      const copy = prev.slice();
      const last = copy[copy.length - 1];
      if (last && last.kind === "message" && last.role === "assistant") {
        copy[copy.length - 1] = { ...last, content: last.content + text };
      } else {
        copy.push({ kind: "message", role: "assistant", content: text });
      }
      return copy;
    });
  }

  function pushToolCall(tc: { id: string; name: string; args: Record<string, unknown> }) {
    setItems((prev) => [
      ...prev,
      { kind: "tool_call", status: "running", expanded: false, ...tc },
    ]);
  }

  function updateToolCall(id: string, patch: Partial<ToolCallItem>) {
    setItems((prev) =>
      prev.map((it) =>
        it.kind === "tool_call" && it.id === id ? { ...it, ...patch } : it,
      ),
    );
  }

  function toggleToolExpanded(id: string) {
    setItems((prev) =>
      prev.map((it) =>
        it.kind === "tool_call" && it.id === id ? { ...it, expanded: !it.expanded } : it,
      ),
    );
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  const isEmpty = items.length === 0;
  const lastIdx = items.length - 1;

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
          items.map((item, i) => {
            if (item.kind === "tool_call") {
              const statusGlyph =
                item.status === "running" ? "⋯" : item.status === "success" ? "✓" : "✗";
              return (
                <div key={`tc-${item.id}-${i}`} className={`tool-call ${item.status}`}>
                  <button
                    className="tool-call-header"
                    onClick={() => toggleToolExpanded(item.id)}
                    title={item.expanded ? "Masquer le résultat" : "Voir le résultat"}
                  >
                    <span className="tool-status">{statusGlyph}</span>
                    <span className="tool-name">{item.name}</span>
                    <span className="tool-args">{formatArgs(item.args)}</span>
                    {item.durationMs !== undefined && (
                      <span className="tool-duration">{item.durationMs} ms</span>
                    )}
                  </button>
                  {item.expanded && item.resultPreview && (
                    <pre className="tool-result">{item.resultPreview}</pre>
                  )}
                </div>
              );
            }

            const msg = item;
            const streaming = busy && i === lastIdx && msg.role === "assistant";
            return (
              <div key={`m-${i}`} className={`bubble-row ${msg.role}`}>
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
