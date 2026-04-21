import { useState } from "react";
import { apiFetch } from "../auth";

type Message = { role: "user" | "assistant"; content: string };

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    setBusy(true);
    setInput("");
    setMessages((m) => [...m, { role: "user", content: text }]);

    try {
      const resp = await apiFetch("/chat", {
        method: "POST",
        body: JSON.stringify({ session_id: sessionId, message: text }),
      });
      const body = await resp.json();
      setSessionId(body.session_id);
      setMessages((m) => [...m, { role: "assistant", content: body.reply }]);
    } catch (err) {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: `Erreur : ${String(err)}` },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="chat">
        {messages.map((msg, i) => (
          <div key={i} className={`bubble ${msg.role}`}>
            {msg.content}
          </div>
        ))}
      </div>
      <div className="chat-input">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
          placeholder="Demande quelque chose au numéricien-assistant…"
          disabled={busy}
        />
        <button onClick={send} disabled={busy}>
          Envoyer
        </button>
      </div>
    </>
  );
}
