import { useState } from "react";
import { Chat } from "./components/Chat";
import { Terminal } from "./components/Terminal";

type TabId = "chat" | "terminal";

export function App() {
  const [tab, setTab] = useState<TabId>("chat");

  return (
    <div className="app">
      <div className="tabs">
        <div
          className={`tab ${tab === "chat" ? "active" : ""}`}
          onClick={() => setTab("chat")}
        >
          Chat
        </div>
        <div
          className={`tab ${tab === "terminal" ? "active" : ""}`}
          onClick={() => setTab("terminal")}
        >
          Terminal (Claude Code)
        </div>
      </div>
      <div className="panel">
        {tab === "chat" ? <Chat /> : <Terminal />}
      </div>
    </div>
  );
}
