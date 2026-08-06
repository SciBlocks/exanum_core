import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { apiFetch } from "./auth";

export type Session = {
  user_id: string;
  session_id: string;
  container_name: string;
  status: string;
  pty_ws_url: string;
};

export type Capability = "terminal" | "web" | "native";

export type Sidecar = {
  user_id: string;
  session_id: string;
  sidecar_name: string;
  container_name: string;
  image: string;
  status: string;
  capabilities: Capability[];
  pty_ws_url: string | null;
  web_proxy_url: string | null;
};

export type SidecarSpec = {
  name: string;
  display_name: string;
  image: string;
  description: string;
  user_mode: string;
  capabilities: Capability[];
};

type Ctx = {
  session: Session | null;
  error: string | null;
  loading: boolean;
  sidecars: Sidecar[];
  catalog: SidecarSpec[];
  startSidecar: (name: string) => Promise<void>;
  /** Lance le conteneur d'un pack. Le nom du sidecar est dérivé du pack côté
   *  backend, à partir du bloc `container:` de son config.yaml — le front n'a
   *  pas à connaître d'image ni de digest. */
  startPackContainer: (pack: string) => Promise<string>;
  stopSidecar: (name: string) => Promise<void>;
  detachTerminal: (sidecarName: string | null) => Promise<{ emulator: string }>;
  launchNative: (sidecarName: string) => Promise<void>;
  refreshSidecars: () => Promise<void>;
  workspaceVersion: number;
  bumpWorkspace: () => void;
};

const SessionContext = createContext<Ctx | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [sidecars, setSidecars] = useState<Sidecar[]>([]);
  const [catalog, setCatalog] = useState<SidecarSpec[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [workspaceVersion, setWorkspaceVersion] = useState(0);
  const createdRef = useRef(false);

  const refreshSidecars = useCallback(async () => {
    if (!session) return;
    try {
      const r = await apiFetch(`/sessions/${session.session_id}/sidecars`);
      if (r.ok) setSidecars(await r.json());
    } catch (err) {
      console.error("refreshSidecars failed", err);
    }
  }, [session]);

  const startSidecar = useCallback(
    async (name: string) => {
      if (!session) throw new Error("no session");
      const r = await apiFetch(`/sessions/${session.session_id}/sidecars`, {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      if (!r.ok) throw new Error(await r.text());
      await refreshSidecars();
    },
    [session, refreshSidecars],
  );

  const startPackContainer = useCallback(
    async (pack: string) => {
      if (!session) throw new Error("no session");
      const r = await apiFetch(`/sessions/${session.session_id}/sidecars`, {
        method: "POST",
        // `name` est renseigné par le backend depuis la spec du pack ; on
        // l'envoie quand même pour que le corps reste valide côté modèle.
        body: JSON.stringify({ name: `pack-${pack}`, pack }),
      });
      if (!r.ok) throw new Error(await r.text());
      const info = await r.json();
      await refreshSidecars();
      return info.sidecar_name as string;
    },
    [session, refreshSidecars],
  );

  const stopSidecar = useCallback(
    async (name: string) => {
      if (!session) throw new Error("no session");
      const r = await apiFetch(
        `/sessions/${session.session_id}/sidecars/${name}`,
        { method: "DELETE" },
      );
      if (!r.ok) throw new Error(await r.text());
      await refreshSidecars();
    },
    [session, refreshSidecars],
  );

  const detachTerminal = useCallback(
    async (sidecarName: string | null) => {
      if (!session) throw new Error("no session");
      const path = sidecarName
        ? `/sessions/${session.session_id}/sidecars/${sidecarName}/detach-terminal`
        : `/sessions/${session.session_id}/detach-terminal`;
      const r = await apiFetch(path, { method: "POST" });
      if (!r.ok) throw new Error(await r.text());
      return (await r.json()) as { emulator: string };
    },
    [session],
  );

  const launchNative = useCallback(
    async (sidecarName: string) => {
      if (!session) throw new Error("no session");
      const r = await apiFetch(
        `/sessions/${session.session_id}/sidecars/${sidecarName}/launch-native`,
        { method: "POST" },
      );
      if (!r.ok) throw new Error(await r.text());
    },
    [session],
  );

  const bumpWorkspace = useCallback(() => {
    setWorkspaceVersion((v) => v + 1);
  }, []);

  // Create the session once on mount.
  useEffect(() => {
    if (createdRef.current) return;
    createdRef.current = true;
    (async () => {
      try {
        const r = await apiFetch("/sessions", { method: "POST" });
        if (!r.ok) {
          setError(`échec de la session : ${await r.text()}`);
          setLoading(false);
          return;
        }
        setSession(await r.json());
      } catch (err) {
        setError(String(err));
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  // Load catalog once.
  useEffect(() => {
    (async () => {
      try {
        const r = await apiFetch("/sidecars/catalog");
        if (r.ok) setCatalog(await r.json());
      } catch (err) {
        console.error("catalog load failed", err);
      }
    })();
  }, []);

  // Periodic sidecar refresh. Poll fast while any sidecar is pulling so the
  // chip flips to "running" quickly after the background pull finishes;
  // drop back to a slow cadence when everything is settled.
  const anyPulling = sidecars.some((s) => s.status === "pulling");
  useEffect(() => {
    if (!session) return;
    const interval = anyPulling ? 2_000 : 10_000;
    refreshSidecars();
    const id = setInterval(refreshSidecars, interval);
    return () => clearInterval(id);
  }, [session, refreshSidecars, anyPulling]);

  return (
    <SessionContext.Provider
      value={{
        session,
        error,
        loading,
        sidecars,
        catalog,
        startSidecar,
        startPackContainer,
        stopSidecar,
        detachTerminal,
        launchNative,
        refreshSidecars,
        workspaceVersion,
        bumpWorkspace,
      }}
    >
      {children}
    </SessionContext.Provider>
  );
}

export function useSession(): Ctx {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession outside SessionProvider");
  return ctx;
}
