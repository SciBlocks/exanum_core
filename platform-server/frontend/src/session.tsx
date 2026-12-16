import { createContext, useCallback, useContext, useState } from "react";
import type { ReactNode } from "react";

/** What the pages share about the user's workspace: a counter bumped when
 *  something wrote into it, so that the file tree reloads.
 *
 *  It used to hold a runner session too — a container per tab, created through
 *  docker-ctrl, which the Workspace page read files through and the Terminal
 *  page opened shells in. Both went with docker-ctrl
 *  (documentation/security/remaining-work.md); the workspace is read by the
 *  backend itself now (`/workspace/tree`, `/workspace/file`). */
type Ctx = {
  workspaceVersion: number;
  bumpWorkspace: () => void;
};

const SessionContext = createContext<Ctx | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [workspaceVersion, setWorkspaceVersion] = useState(0);
  const bumpWorkspace = useCallback(() => setWorkspaceVersion((v) => v + 1), []);
  return (
    <SessionContext.Provider value={{ workspaceVersion, bumpWorkspace }}>
      {children}
    </SessionContext.Provider>
  );
}

export function useSession(): Ctx {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession outside SessionProvider");
  return ctx;
}
