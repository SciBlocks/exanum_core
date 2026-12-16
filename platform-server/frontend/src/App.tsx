import { useEffect, useState } from "react";
import { Chat } from "./components/Chat";
import { Terminal } from "./components/Terminal";
import { Workspace } from "./components/Workspace";
import { Packs } from "./components/Packs";
import { Methods } from "./components/Methods";
import { Execution } from "./components/Execution";
import { DockedContainer } from "./components/DockedContainer";
import { DaemonStatus } from "./components/DaemonStatus";
import { apiFetch, authConfig, signOut } from "./auth";
import { SessionProvider } from "./session";

type TabId = "chat" | "packs" | "methods" | "execution" | "terminal" | "workspace";
type Health = "unknown" | "online" | "offline";

type Me = { user_id: string; name: string | null; email: string | null };

export function App() {
  return (
    <SessionProvider>
      <Shell />
    </SessionProvider>
  );
}

function Shell() {
  const [tab, setTab] = useState<TabId>("chat");
  // Le conteneur lancé depuis la page d'un pack s'amarre sous le chat. Un seul
  // à la fois, délibérément : c'est l'outil de la conversation en cours, pas une
  // collection à gérer. Pour plusieurs environnements côte à côte, l'onglet
  // Terminal existe toujours.
  const [docked, setDocked] = useState<string | null>(null);
  const [health, setHealth] = useState<Health>("unknown");
  // Only a thin server has a daemon to show (documentation/design/thin-server.md).
  const [thin, setThin] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [canSignOut, setCanSignOut] = useState(false);
  useEffect(() => {
    authConfig().then((c) => setCanSignOut(c.mode === "keycloak"));
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function ping() {
      try {
        const r = await fetch("/api/healthz");
        if (!cancelled) setHealth(r.ok ? "online" : "offline");
        if (!cancelled && r.ok) setThin((await r.json()).role === "server");
      } catch {
        if (!cancelled) setHealth("offline");
      }
    }
    ping();
    const id = setInterval(ping, 5000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const r = await apiFetch("/me");
        if (r.ok) setMe(await r.json());
      } catch {
        /* ignore */
      }
    })();
  }, []);

  return (
    <div className="app">
      <header className="header">
        <div className="logo">
          <div className="logo-icon">Eu</div>
          <div className="logo-text">
            Exa<span>Num</span>
          </div>
        </div>
        <div className="status-badge">
          <span className={`status-dot ${health === "unknown" ? "" : health}`} />
          <span>
            {health === "online"
              ? "backend online"
              : health === "offline"
                ? "backend offline"
                : "…"}
          </span>
        </div>
        {thin && <DaemonStatus />}
        <div className="header-spacer" />
        {me && (
          <div className="user-pill">
            <svg
              width="12"
              height="12"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
              <circle cx="12" cy="7" r="4" />
            </svg>
            <strong>{me.name || me.user_id}</strong>
            {canSignOut && (
              <button className="btn btn-ghost user-signout" onClick={() => signOut()}>
                Sign out
              </button>
            )}
          </div>
        )}
      </header>

      <div className="main">
        <nav className="sidebar">
          <div className="nav-section-label">Workspace</div>
          <NavBtn id="chat" tab={tab} setTab={setTab} label="Chat">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </NavBtn>
          <NavBtn id="packs" tab={tab} setTab={setTab} label="Packs">
            <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
            <polyline points="3.27 6.96 12 12.01 20.73 6.96" />
            <line x1="12" y1="22.08" x2="12" y2="12" />
          </NavBtn>
          {/* After Packs, and before the tools: a method is a specialist's
              procedure, so it reads next to the specialists rather than next to
              the shell. Browsing lives here; CAPITALISING lives beside the chat
              composer, because it is an action on a session. */}
          <NavBtn id="methods" tab={tab} setTab={setTab} label="Methods">
            <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
            <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
            <line x1="9" y1="7" x2="16" y2="7" />
            <line x1="9" y1="11" x2="16" y2="11" />
          </NavBtn>
          {/* Where calculations run: the user's control, never an agent's. */}
          <NavBtn id="execution" tab={tab} setTab={setTab} label="Execution">
            <rect x="3" y="4" width="18" height="12" rx="2" />
            <line x1="8" y1="20" x2="16" y2="20" />
            <line x1="12" y1="16" x2="12" y2="20" />
          </NavBtn>
          <NavBtn id="terminal" tab={tab} setTab={setTab} label="Terminal">
            <polyline points="4 17 10 11 4 5" />
            <line x1="12" y1="19" x2="20" y2="19" />
          </NavBtn>
          <NavBtn id="workspace" tab={tab} setTab={setTab} label="Workspace">
            <path d="M3 7h18M3 12h18M3 17h18" />
          </NavBtn>

          <div className="nav-section-label">Coming soon</div>
          <button className="nav-btn" disabled>
            <svg
              className="nav-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <polyline points="14 2 14 8 20 8" />
            </svg>
            <span>Provenance</span>
            <span className="nav-badge">soon</span>
          </button>
          <button className="nav-btn" disabled>
            <svg
              className="nav-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <rect x="2" y="3" width="20" height="14" rx="2" />
              <line x1="8" y1="21" x2="16" y2="21" />
              <line x1="12" y1="17" x2="12" y2="21" />
            </svg>
            <span>HPC</span>
            <span className="nav-badge">soon</span>
          </button>

        </nav>

        <main className="content">
          <div style={{ display: tab === "chat" ? "flex" : "none", flex: 1, flexDirection: "column", overflow: "hidden" }}>
            {/* Le chat prend ce qui reste : c'est le dock qui porte sa hauteur,
                pour que la poignée de redimensionnement ait un seul maître. */}
            <div style={{ flex: 1, display: "flex", flexDirection: "column", overflow: "hidden", minHeight: 0 }}>
              <Chat />
            </div>
            {docked && (
              <DockedContainer sidecarName={docked} onClose={() => setDocked(null)} />
            )}
          </div>
          <div style={{ display: tab === "packs" ? "flex" : "none", flex: 1, flexDirection: "column", overflow: "hidden" }}>
            <Packs
              onLaunched={(name) => {
                setDocked(name);
                setTab("chat");
              }}
            />
          </div>
          <div style={{ display: tab === "methods" ? "flex" : "none", flex: 1, flexDirection: "column", overflow: "hidden" }}>
            <Methods />
          </div>
          <div style={{ display: tab === "execution" ? "flex" : "none", flex: 1, flexDirection: "column", overflow: "hidden" }}>
            <Execution />
          </div>
          <div style={{ display: tab === "terminal" ? "flex" : "none", flex: 1, flexDirection: "column", overflow: "hidden" }}>
            <Terminal />
          </div>
          <div style={{ display: tab === "workspace" ? "flex" : "none", flex: 1, flexDirection: "column", overflow: "hidden" }}>
            <Workspace />
          </div>
        </main>
      </div>
    </div>
  );
}

function NavBtn({
  id,
  tab,
  setTab,
  label,
  children,
}: {
  id: TabId;
  tab: TabId;
  setTab: (t: TabId) => void;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <button
      className={`nav-btn ${tab === id ? "active" : ""}`}
      onClick={() => setTab(id)}
    >
      <svg
        className="nav-icon"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {children}
      </svg>
      <span>{label}</span>
    </button>
  );
}
