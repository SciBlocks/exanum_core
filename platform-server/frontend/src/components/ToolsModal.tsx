// Modal catalogue d'outils — l'user active/désactive les modules, ouvre la roue ⚙
// pour granularité par fonction et clés API. Le contenu est entièrement dynamique :
// le serveur (GET /tools/catalog) est la source de vérité.
//
// Design en 2 niveaux :
//   - Modal principal : liste par catégorie, toggle module, roue ⚙
//   - Modal secondaire (ToolSettings) : fonctions cochables, clés API, options
//
// Voir UI_evolution.md (axe 2 trust surface, axe 1 entrées guidées) et
// Memory_architecture.md.

import { useEffect, useState, useCallback } from "react";
import { getToken } from "../auth";

// ── Types alignés sur le backend (catalog.py) ──────────────────────────

type ToolKind = "chat_tool" | "memory" | "apptainer" | "pack";

interface FunctionEntry {
  name: string;
  default_enabled: boolean;
  description: string;
}

export interface CatalogEntry {
  id: string;
  kind: ToolKind;
  category: string;
  display_name: string;
  icon: string;
  description: string;
  default_enabled: boolean;
  requires_role: string[] | null;
  config_schema: { api_keys?: { name: string; label?: string }[]; options?: unknown[] };
  // chat_tool / memory only
  functions?: FunctionEntry[];
  expose_as?: string | null;
  // memory only
  origin?: "standalone" | "linked_to_apptainer";
  linked_apptainer?: string | null;
  // apptainer only
  sidecar_name?: string;
  has_memory_pack?: boolean;
  memory_id?: string | null;
}

interface UserToolPrefs {
  module: boolean;
  functions: string[] | null;
  options: Record<string, unknown>;
}

export interface MyToolsResponse {
  prefs: { enabled: Record<string, UserToolPrefs> };
  api_keys_status: Record<string, Record<string, boolean>>;
  /** "local" behind the relay: keys are set on the daemon's machine, not here. */
  key_entry?: { mode: "form" | "local"; command?: string };
  warnings: string[];
}

/** Le nombre affiché sur le badge « + Outils ».
 *
 *  Ici et pas dans Chat.tsx : la règle a deux pièges, et les deux se sont
 *  produits quand le badge la relisait de son côté. Les préférences sont sous
 *  `prefs.enabled` et non à la racine — d'où un compte qui valait 0 tant que
 *  personne n'avait ouvert la fenêtre. Et une entrée présente n'est pas une
 *  entrée active : `module: false` reste inscrite pour garder ses fonctions et
 *  ses options en réserve. */
export function countActiveTools(prefs: MyToolsResponse): number {
  return Object.values(prefs.prefs.enabled).filter((p) => p.module).length;
}

interface CatalogResponse {
  options: Record<string, unknown>;
  entries: CatalogEntry[];
}

// ── Helpers HTTP ────────────────────────────────────────────────────────

async function authedFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const token = await getToken();
  return fetch(url, {
    ...init,
    headers: {
      ...(init.headers || {}),
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
  });
}

// Catégorie d'affichage : on garde l'ordre déterministe, peu importe l'ordre
// dans lequel le backend liste les entries.
const CATEGORY_ORDER: { id: string; label: string }[] = [
  { id: "packs", label: "Packs" },
  { id: "materials", label: "Materials" },
  { id: "ecosystem", label: "Ecosystem memories" },
  { id: "compute", label: "Apptainers (compute)" },
  { id: "workspace", label: "Workspace" },
  { id: "other", label: "Other" },
];

function groupByCategory(entries: CatalogEntry[]): Map<string, CatalogEntry[]> {
  const grouped = new Map<string, CatalogEntry[]>();
  for (const cat of CATEGORY_ORDER) grouped.set(cat.id, []);
  for (const e of entries) {
    const bucket = grouped.get(e.category) ?? grouped.get("other")!;
    bucket.push(e);
  }
  return grouped;
}

// ── Composant principal ────────────────────────────────────────────────

interface ToolsModalProps {
  open: boolean;
  onClose: () => void;
  // Notifie le parent quand le nb d'outils actifs change → pour le badge du bouton.
  onActiveCountChange?: (count: number) => void;
}

export function ToolsModal({ open, onClose, onActiveCountChange }: ToolsModalProps) {
  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [myTools, setMyTools] = useState<MyToolsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Outil dont la roue ⚙ est ouverte (sub-modal). null = aucune.
  const [settingsForId, setSettingsForId] = useState<string | null>(null);

  // ── Fetch catalogue + prefs (refetch à chaque ouverture) ─────────────
  const refetch = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [catResp, prefsResp] = await Promise.all([
        authedFetch("/api/tools/catalog"),
        authedFetch("/api/me/tools"),
      ]);
      if (!catResp.ok) throw new Error(`catalog HTTP ${catResp.status}`);
      if (!prefsResp.ok) throw new Error(`prefs HTTP ${prefsResp.status}`);
      const cat: CatalogResponse = await catResp.json();
      const prefs: MyToolsResponse = await prefsResp.json();
      setCatalog(cat);
      setMyTools(prefs);
      onActiveCountChange?.(countActiveTools(prefs));
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [onActiveCountChange]);

  useEffect(() => {
    if (open) refetch();
  }, [open, refetch]);

  // ── Toggle module on/off (PUT /me/tools) ─────────────────────────────
  const toggleModule = async (entry: CatalogEntry) => {
    if (!myTools) return;
    const current = myTools.prefs.enabled[entry.id];
    const isPack = entry.kind === "pack";
    const enabled = isPack
      ? !(current?.module ?? entry.default_enabled)
      : !(current?.module ?? false);
    const newPrefs: Record<string, UserToolPrefs> = { ...myTools.prefs.enabled };
    if (isPack) {
      // Toujours écrit, jamais supprimé : pour un pack, l'absence de préférence
      // signifie « disponible ». Retirer l'entrée rallumerait ce qu'on éteint.
      newPrefs[entry.id] = { module: enabled, functions: null, options: {} };
    } else if (enabled) {
      // Activation : on prend les fonctions par défaut du catalogue.
      newPrefs[entry.id] = { module: true, functions: null, options: {} };
    } else {
      // Désactivation : on enlève l'entrée (équivalent à module=false côté backend).
      delete newPrefs[entry.id];
    }
    const resp = await authedFetch("/api/me/tools", {
      method: "PUT",
      body: JSON.stringify({ enabled: newPrefs }),
    });
    if (!resp.ok) {
      setError(`save failed: HTTP ${resp.status}`);
      return;
    }
    const updated: MyToolsResponse = await resp.json();
    setMyTools(updated);
    onActiveCountChange?.(countActiveTools(updated));
  };

  if (!open) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal tools-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Available tools</h2>
          <button className="modal-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>

        <div className="modal-body">
          {loading && <div className="modal-loading">Loading…</div>}
          {error && <div className="modal-error">{error}</div>}

          {catalog && myTools && !loading && (
            <ToolsCatalog
              catalog={catalog}
              myTools={myTools}
              onToggle={toggleModule}
              onOpenSettings={setSettingsForId}
            />
          )}
        </div>

        <div className="modal-footer">
          <span className="modal-hint">
            Changes are saved automatically.
          </span>
          <button className="btn btn-ghost" onClick={onClose}>Close</button>
        </div>

        {settingsForId && catalog && myTools && (
          <ToolSettingsModal
            entry={catalog.entries.find((e) => e.id === settingsForId)!}
            currentPrefs={myTools.prefs.enabled[settingsForId]}
            apiKeysStatus={myTools.api_keys_status[settingsForId] || {}}
            keyCommand={myTools.key_entry?.mode === "local" ? myTools.key_entry.command : undefined}
            onClose={() => setSettingsForId(null)}
            onSaved={refetch}
          />
        )}
      </div>
    </div>
  );
}

// ── Sous-composant : grille catégorisée des outils ─────────────────────

interface ToolsCatalogProps {
  catalog: CatalogResponse;
  myTools: MyToolsResponse;
  onToggle: (entry: CatalogEntry) => void;
  onOpenSettings: (id: string) => void;
}

/** Whether an entry counts as on, with no stored preference to go by.
 *
 *  A tool defaults to off and the tick adds it; a pack defaults to ON and the
 *  tick takes it away — installed means available. Reading the stored value
 *  alone would show every freshly installed pack as switched off, which is the
 *  opposite of what happened. */
function isActive(entry: CatalogEntry, myTools: MyToolsResponse): boolean {
  const stored = myTools.prefs.enabled[entry.id];
  if (stored === undefined) return entry.kind === "pack" && entry.default_enabled;
  return !!stored.module;
}

function ToolsCatalog({ catalog, myTools, onToggle, onOpenSettings }: ToolsCatalogProps) {
  const grouped = groupByCategory(catalog.entries);

  return (
    <>
      {CATEGORY_ORDER.filter(({ id }) => (grouped.get(id) ?? []).length > 0).map(
        ({ id, label }) => (
          <section key={id} className="tools-category">
            <h3 className="tools-category-title">{label}</h3>
            {id === "packs" && (
              <p className="tools-category-note">
                Installed packs are available to the assistant, which connects one
                when the conversation needs it. Untick a pack to keep it out of
                reach — it stays installed, and the assistant is told it was
                switched off rather than left to guess.
              </p>
            )}
            <ul className="tools-list">
              {(grouped.get(id) ?? []).map((entry) => (
                <ToolRow
                  key={entry.id}
                  entry={entry}
                  active={isActive(entry, myTools)}
                  onToggle={() => onToggle(entry)}
                  onSettings={() => onOpenSettings(entry.id)}
                />
              ))}
            </ul>
          </section>
        ),
      )}
    </>
  );
}

// ── Une ligne du catalogue ─────────────────────────────────────────────

interface ApptainerStatusResponse {
  tool_id: string;
  state: "ready" | "not_installed" | "downloading" | "failed" | "unknown";
  progress: number | null;
  size_bytes: number | null;
  error: string | null;
}

interface ToolRowProps {
  entry: CatalogEntry;
  active: boolean;
  onToggle: () => void;
  onSettings: () => void;
}

function ToolRow({ entry, active, onToggle, onSettings }: ToolRowProps) {
  const isApptainer = entry.kind === "apptainer";

  // Statut apptainer fetché à la demande. Au MVP on ne poll pas en continu :
  // un fetch initial suffit pour afficher l'état. Plus tard, polling pendant
  // un downloading.
  const [apptainerStatus, setApptainerStatus] = useState<ApptainerStatusResponse | null>(null);

  useEffect(() => {
    if (!isApptainer) return;
    let cancelled = false;
    (async () => {
      try {
        const resp = await authedFetch(`/api/tools/apptainers/${entry.id}/status`);
        if (!resp.ok) return;
        const body: ApptainerStatusResponse = await resp.json();
        if (!cancelled) setApptainerStatus(body);
      } catch {
        /* silent */
      }
    })();
    return () => { cancelled = true; };
  }, [entry.id, isApptainer]);

  const apptainerInstall = async () => {
    const resp = await authedFetch(`/api/tools/apptainers/${entry.id}/install`, {
      method: "POST",
    });
    if (resp.status === 501) {
      // MVP: install pas encore branchée. On informe l'user gentiment.
      setApptainerStatus((s) => ({
        ...(s ?? { tool_id: entry.id, state: "unknown", progress: null, size_bytes: null, error: null }),
        state: "unknown",
        error: "A dedicated install is not available yet — use the Sidecars panel to start this container (the image is downloaded on first launch).",
      }));
      return;
    }
    if (resp.ok) {
      const body: ApptainerStatusResponse = await resp.json();
      setApptainerStatus(body);
    }
  };

  return (
    <li className={`tool-row ${active ? "active" : ""}`}>
      <label className="tool-toggle">
        <input
          type="checkbox"
          checked={active}
          onChange={onToggle}
          disabled={isApptainer}  /* gestion par bouton install dédié, pas par toggle */
        />
        <span className="tool-icon">{entry.icon}</span>
        <span className="tool-meta">
          <span className="tool-name">{entry.display_name}</span>
          <span className="tool-desc">{entry.description}</span>
          {entry.kind === "memory" && entry.origin === "linked_to_apptainer" && (
            <span className="tool-badge linked">
              ⚛ linked to {entry.linked_apptainer}
            </span>
          )}
          {isApptainer && apptainerStatus && (
            <ApptainerStatusBadge status={apptainerStatus} onInstall={apptainerInstall} />
          )}
        </span>
      </label>
      {entry.kind !== "pack" && (
        <button className="tool-settings-btn" onClick={onSettings} title="Settings">
          ⚙
        </button>
      )}
    </li>
  );
}

// ── Badge d'état d'un apptainer (status + bouton install si pas encore là) ──
function ApptainerStatusBadge({
  status,
  onInstall,
}: {
  status: ApptainerStatusResponse;
  onInstall: () => void;
}) {
  if (status.state === "ready") {
    return <span className="tool-badge ready">✓ installed</span>;
  }
  if (status.state === "downloading") {
    return (
      <span className="tool-badge downloading">
        ⏳ downloading {status.progress ?? "?"}%
      </span>
    );
  }
  if (status.state === "failed") {
    return (
      <span className="tool-badge failed" title={status.error || "failed"}>
        ✗ install failed
      </span>
    );
  }
  if (status.state === "not_installed") {
    return (
      <span className="apptainer-install-row">
        <span className="tool-badge soon">not installed</span>
        <button className="btn btn-ghost btn-tiny" onClick={onInstall}>Install</button>
      </span>
    );
  }
  // unknown — le serveur n'a pas pu déterminer l'état (docker-ctrl injoignable
  // ou endpoint dédié pas encore branché côté agent local).
  return (
    <span className="tool-badge soon" title={status.error || ""}>
      state unknown
      {status.error && <> — {status.error}</>}
    </span>
  );
}

// ── Sub-modal : settings par outil ─────────────────────────────────────

interface ToolSettingsModalProps {
  entry: CatalogEntry;
  currentPrefs: UserToolPrefs | undefined;
  apiKeysStatus: Record<string, boolean>;
  /** Set behind the relay: the command that sets a key, instead of a field. */
  keyCommand?: string;
  onClose: () => void;
  onSaved: () => void;
}

function ToolSettingsModal({
  entry,
  currentPrefs,
  apiKeysStatus,
  keyCommand,
  onClose,
  onSaved,
}: ToolSettingsModalProps) {
  const moduleEnabled = currentPrefs?.module ?? false;

  // État local pour les fonctions cochées. Initialisé depuis prefs ou défaut catalogue.
  const initialFns =
    currentPrefs?.functions ??
    entry.functions?.filter((f) => f.default_enabled).map((f) => f.name) ??
    [];

  const [selectedFns, setSelectedFns] = useState<string[]>(initialFns);
  const [apiKeyInputs, setApiKeyInputs] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleFn = (name: string) => {
    setSelectedFns((prev) =>
      prev.includes(name) ? prev.filter((n) => n !== name) : [...prev, name],
    );
  };

  const saveFunctions = async () => {
    setSaving(true);
    setError(null);
    try {
      // On reconstruit le payload complet : on part des prefs serveur actuelles
      // et on remplace juste l'entrée concernée. On lit fresh depuis l'API
      // pour ne pas écraser des changements concurrents.
      const respPrefs = await authedFetch("/api/me/tools");
      const current: MyToolsResponse = await respPrefs.json();
      const enabled = { ...current.prefs.enabled };
      enabled[entry.id] = {
        module: true,
        functions: selectedFns,
        options: currentPrefs?.options || {},
      };
      // Cohérence : 0 fonction → équivalent à module disabled (cf. prefs.py).
      // Le backend gère ça aussi mais on évite l'aller-retour.
      if (selectedFns.length === 0) {
        delete enabled[entry.id];
      }
      const resp = await authedFetch("/api/me/tools", {
        method: "PUT",
        body: JSON.stringify({ enabled }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      onSaved();
      onClose();
    } catch (e) {
      setError(String(e));
    } finally {
      setSaving(false);
    }
  };

  const saveApiKey = async (envName: string) => {
    const value = apiKeyInputs[envName];
    if (!value) return;
    setSaving(true);
    setError(null);
    try {
      const resp = await authedFetch(`/api/me/tools/${entry.id}/api-key`, {
        method: "PUT",
        body: JSON.stringify({ env_name: envName, value }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      // Reset l'input + refetch pour mettre à jour le statut "set/not set".
      setApiKeyInputs({ ...apiKeyInputs, [envName]: "" });
      onSaved();
    } catch (e) {
      setError(String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop nested" onClick={onClose}>
      <div className="modal tools-settings-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>
            <span className="tool-icon">{entry.icon}</span> {entry.display_name}
          </h2>
          <button className="modal-close" onClick={onClose} aria-label="Close">×</button>
        </div>

        <div className="modal-body">
          <p className="tool-settings-desc">{entry.description}</p>

          {!moduleEnabled && (
            <div className="modal-warning">
              Enable this tool in the list first to configure its functions.
            </div>
          )}

          {entry.functions && entry.functions.length > 0 && moduleEnabled && (
            <section className="settings-section">
              <h3>Active functions</h3>
              <ul className="functions-list">
                {entry.functions.map((fn) => (
                  <li key={fn.name}>
                    <label>
                      <input
                        type="checkbox"
                        checked={selectedFns.includes(fn.name)}
                        onChange={() => toggleFn(fn.name)}
                      />
                      <span className="fn-name">{fn.name}</span>
                      <span className="fn-desc">{fn.description}</span>
                    </label>
                  </li>
                ))}
              </ul>
              {selectedFns.length === 0 && (
                <div className="modal-warning">
                  No function selected → the tool will be disabled on save.
                </div>
              )}
            </section>
          )}

          {entry.config_schema?.api_keys && entry.config_schema.api_keys.length > 0 && (
            <section className="settings-section">
              <h3>API keys</h3>
              <ul className="api-keys-list">
                {entry.config_schema.api_keys.map((k) => (
                  <li key={k.name}>
                    <div className="api-key-label">
                      {k.label || k.name}
                      {apiKeysStatus[k.name] && (
                        <span className="api-key-set-badge">✓ set</span>
                      )}
                    </div>
                    {keyCommand ? (
                      <div className="execution-key-local">
                        {apiKeysStatus[k.name] ? "Set on your machine. To replace it, run there:"
                                               : "On the machine running your daemon, run:"}
                        <code>{`${keyCommand} tool:${entry.id}:${k.name}`}</code>
                      </div>
                    ) : (
                    <div className="api-key-input-row">
                      <input
                        type="password"
                        placeholder={apiKeysStatus[k.name] ? "•••••••• (leave empty to keep)" : "value"}
                        value={apiKeyInputs[k.name] || ""}
                        onChange={(e) =>
                          setApiKeyInputs({ ...apiKeyInputs, [k.name]: e.target.value })
                        }
                      />
                      <button
                        className="btn btn-ghost"
                        onClick={() => saveApiKey(k.name)}
                        disabled={saving || !apiKeyInputs[k.name]}
                      >
                        Save
                      </button>
                    </div>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {error && <div className="modal-error">{error}</div>}
        </div>

        <div className="modal-footer">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          {moduleEnabled && entry.functions && entry.functions.length > 0 && (
            <button
              className="btn btn-primary"
              onClick={saveFunctions}
              disabled={saving}
            >
              {saving ? "Saving…" : "Save functions"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
