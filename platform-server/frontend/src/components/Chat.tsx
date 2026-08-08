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
import MethodReview from "./MethodReview";
import { ToolsModal, countActiveTools } from "./ToolsModal";
import Transcript, { type TranscriptHandle } from "./Transcript";

function autosize(el: HTMLTextAreaElement) {
  el.style.height = "auto";
  el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
}

/** Tokens billed since this session opened. Input and output stay apart all the
 * way to the screen: they have different prices and different energy costs, and
 * a single figure would hide the split the moment anyone wants either. */
type Usage = { input: number; output: number };

const groups = new Intl.NumberFormat("fr-FR");

export function Chat() {
  const [input, setInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  // null until the first model call, and null it stays with a provider that
  // reports no usage — "not measured" must not render as "measured zero".
  const [usage, setUsage] = useState<Usage | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const transcriptRef = useRef<TranscriptHandle | null>(null);

  const [toolsModalOpen, setToolsModalOpen] = useState(false);
  const [activeToolsCount, setActiveToolsCount] = useState<number | null>(null);
  const [reviewOpen, setReviewOpen] = useState(false);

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
      if (evt.type === "usage" && evt.usage) {
        // The running total rides on every event, so the counter is read rather
        // than accumulated here: a reload mid-conversation would otherwise
        // restart from zero while the session kept climbing.
        const u = evt.usage as Record<string, number>;
        setUsage({ input: u.session_input_tokens, output: u.session_output_tokens });
      }
      transcriptRef.current?.push(evt);
    }
  }

  /* "Capitaliser" — the promotion gesture's first move, and only the first.
   *
   * It sends a distillation instruction into the ordinary conversation and
   * opens the review. Nothing is written to the library here: the agent writes
   * a DRAFT into its own workspace with the write_file it already has, and the
   * platform is what promotes it once a person has corrected it. That is why
   * this button adds no capability to the model — it adds a message.
   *
   * The prompt comes from the server rather than living here: it is a prompt,
   * it will be corrected as we learn what a good draft looks like, and it goes
   * through the transcript so the user sees what the agent was asked. */
  async function capitalise() {
    if (busy) return;
    try {
      const resp = await apiFetch("/methods/promotion/prompt");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const { prompt } = (await resp.json()) as { prompt: string };
      await send(prompt);
      setReviewOpen(true);
    } catch (err) {
      transcriptRef.current?.push({
        type: "error",
        error: `Impossible de lancer la capitalisation (${String(err)}).`,
      });
    }
  }

  async function send(override?: string) {
    const text = (override ?? input).trim();
    if (!text || busy) return;

    setBusy(true);
    // Only what the user typed is cleared. A platform-supplied message must not
    // wipe a half-written one out from under them.
    if (override === undefined) {
      setInput("");
      if (textareaRef.current) textareaRef.current.style.height = "auto";
    }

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
      setStopping(false);
      abortRef.current = null;
    }
  }

  /** Interrupt the running turn.
   *
   * The server call is the one that matters and it comes first: the turn is a
   * task on the controller, not on this request, so aborting the fetch alone
   * would only blind us to a turn that kept running — still calling tools, still
   * paying for tokens. Cancelling publishes `turn_ended`, which closes the
   * stream on its own, so the reader below needs no help in the normal case.
   *
   * The abort is the fallback for the abnormal one: if the cancel request itself
   * fails, the UI would otherwise stay stuck on "En cours" forever.
   */
  async function stop() {
    if (!busy || stopping) return;
    setStopping(true);
    try {
      const t = await getToken();
      const resp = await fetch("/api/chat/cancel", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${t}`,
        },
        body: JSON.stringify({ session_id: sessionId }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const body = (await resp.json()) as { ok?: boolean };
      if (!body.ok) {
        // The server had nothing to interrupt — the turn ended between the click
        // and the request. Not worth an error card: it is a race, and the reader
        // is about to release `busy` on its own. The abort is only here so a
        // stream that somehow stayed open cannot strand the button on "Arrêt…".
        abortRef.current?.abort();
      }
    } catch (err) {
      transcriptRef.current?.push({
        type: "error",
        error: `L'arrêt n'a pas abouti (${String(err)}) — le tour continue peut-être côté serveur.`,
      });
      abortRef.current?.abort();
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
          {/* Capitalising is a gesture ON THIS SESSION, which is why it lives
              beside the composer and not in the Packs page. Browsing the
              library is a different act, and it belongs to a panel. */}
          <button
            className="btn btn-ghost composer-tools-btn"
            onClick={() => void capitalise()}
            disabled={busy || !sessionId}
            title="Distiller cette session en méthode réutilisable. L'agent écrit un brouillon ; vous le corrigez et le validez avant qu'il entre dans la bibliothèque."
          >
            ★ Capitaliser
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
          {/* One button, two states — the desktop GUI does the same. Stop must
              be exactly where Send was: it is wanted in a hurry, and hunting
              for it is the whole reason a runaway turn feels unstoppable. */}
          {busy ? (
            <button
              className="btn btn-stop"
              onClick={() => void stop()}
              disabled={stopping}
              title="Interrompre le tour en cours"
            >
              {stopping ? "Arrêt…" : "Arrêter"}
            </button>
          ) : (
            <button
              className="btn btn-primary"
              onClick={() => void send()}
              disabled={!input.trim()}
            >
              Envoyer
            </button>
          )}
        </div>
        <div className="composer-hint">
          <span>{sessionId ? `session ${sessionId}` : "prêt"}</span>
          {usage && (
            <span
              className="composer-usage"
              title={`Tokens utilisés depuis le début de la session — ${groups.format(
                usage.input,
              )} en entrée, ${groups.format(usage.output)} en sortie. Les entrées se recouvrent d'un appel à l'autre : un tour avec outils renvoie la conversation à chaque itération.`}
            >
              ↑ {groups.format(usage.input)} · ↓ {groups.format(usage.output)}
            </span>
          )}
        </div>
      </div>

      <ToolsModal
        open={toolsModalOpen}
        onClose={() => setToolsModalOpen(false)}
        onActiveCountChange={setActiveToolsCount}
      />

      <MethodReview open={reviewOpen} onClose={() => setReviewOpen(false)} />
    </section>
  );
}
