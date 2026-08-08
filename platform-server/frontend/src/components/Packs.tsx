// La page des packs : la liste des spécialistes installés, et ce que chacun sait
// montrer.
//
// Rien ici ne sait ce qu'est une mémoire, une ontologie ou un optimiseur. Les
// onglets sont RENDUS DEPUIS LA RÉPONSE du backend (GET /packs/{name}/panels),
// qui les tient lui-même de `pack_kit.panels` : chaque bibliothèque déclare son
// interface, la plateforme se contente de composer. Un kit qui arrive demain avec
// un composant inconnu gagne son onglet sans qu'une ligne de ce fichier bouge —
// c'est tout l'intérêt du contrat, et c'est la seule règle à ne pas casser en
// modifiant ce composant.
//
// Les seuls onglets écrits en dur sont ceux que la plateforme ajoute d'elle-même,
// et ils sont désactivés tant que la fonctionnalité derrière n'est pas tranchée.

import { useCallback, useEffect, useState } from "react";
import { apiFetch, forgetBackendReady } from "../auth";
import { useSession } from "../session";

// ── Types alignés sur platform_backend/panels.py ───────────────────────

interface PanelSpec {
  id: string;
  label: string;
  kind: "process" | "assets";
  capabilities: string[];
  description: string;
  provider: string;
  granted: string[];
  url: string;
}

// `container: null` n'est pas un manque : un pack d'infrastructure renseigne sur
// des machines qu'il ne fait pas tourner. C'est la distinction que cette page
// rend visible — un pack lié à un conteneur se lance, les autres se consultent.
interface ContainerSpec {
  name: string;
  display_name: string;
  image: string;
  runtime: string;
  code_version: string;
  sif_sha256: string | null;
}

interface PackSummary {
  name: string;
  version: string;
  description: string;
  aliases: string[];
  surface: string;
  offers_llm: boolean;
  container: ContainerSpec | null;
  panels: { id: string; label: string; description: string }[];
}

// Onglets que la plateforme ajoute au kit, par-dessus ceux des bibliothèques.
// `enabled: false` réserve la place sans promettre le mécanisme : le chat direct
// avec l'agent d'un pack contournerait la délégation par l'agent de tête, ce qui
// est une décision de modèle de session et pas d'interface.
const PLATFORM_TABS = [
  { id: "chat", label: "Dialogue", enabled: false, why: "à venir — passe par l'agent de tête pour l'instant" },
  { id: "config", label: "Configuration", enabled: false, why: "à venir" },
] as const;

export function Packs({ onLaunched }: { onLaunched: (sidecarName: string) => void }) {
  const [packs, setPacks] = useState<PackSummary[] | null>(null);
  const [capabilities, setCapabilities] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  // Installing is a page and not a dialog: it can fail in ways worth reading,
  // and what it reports afterwards — an empty memory, a refused surface — is
  // not something to dismiss with a close button.
  const [installing, setInstalling] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // `apiFetch` attend déjà que le backend écoute (voir auth.ts), ce qui suffit
  // au démarrage de la pile. Le bouton couvre le reste : un backend relancé,
  // ou parti plus lentement que le délai d'attente.
  const load = useCallback(async () => {
    setErr(null);
    try {
      const r = await apiFetch("/packs");
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const body = await r.json();
      setPacks(body.packs);
      setCapabilities(body.capabilities || []);
    } catch (e) {
      setErr(String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (err)
    return (
      <div className="packs-empty">
        <p>Impossible de lire les packs : {err}</p>
        <button
          className="pack-back"
          style={{ marginTop: 12 }}
          onClick={() => {
            forgetBackendReady();
            void load();
          }}
        >
          réessayer
        </button>
      </div>
    );
  if (!packs) return <div className="packs-empty">chargement…</div>;
  if (packs.length === 0)
    return (
      <div className="packs-empty">
        Aucun pack installé. Un pack est un spécialiste livré comme machinerie —
        voir <code>packs/_template/</code>.
      </div>
    );

  if (installing) {
    return (
      <InstallPack
        onBack={() => setInstalling(false)}
        onInstalled={(name) => {
          setInstalling(false);
          void load().then(() => setSelected(name));
        }}
      />
    );
  }

  const current = packs.find((p) => p.name === selected);

  if (current) {
    return (
      <PackDetail
        pack={current}
        capabilities={capabilities}
        onBack={() => setSelected(null)}
        onLaunched={onLaunched}
      />
    );
  }

  return (
    <div className="packs-page">
      <div className="packs-head">
        <h2>Packs installés</h2>
        <p>
          Chacun connaît un code, une infrastructure, un métier. L'agent de tête
          les connecte au fil de la conversation ; cette page est là pour les
          regarder de près.
        </p>
      </div>
      <div className="pack-grid">
        {packs.map((p) => (
          <button key={p.name} className="pack-card" onClick={() => setSelected(p.name)}>
            <div className="pack-card-head">
              <span className="pack-card-name">{p.name}</span>
              {p.version && <span className="pack-card-version">v{p.version}</span>}
            </div>
            <p className="pack-card-desc">{p.description || "—"}</p>
            <div className="pack-card-foot">
              {p.container && (
                <span className="pack-chip container" title={p.container.image}>
                  {p.container.code_version
                    ? `conteneur ${p.container.code_version}`
                    : "conteneur"}
                </span>
              )}
              {p.panels.map((panel) => (
                <span key={panel.id} className="pack-chip">
                  {panel.label}
                </span>
              ))}
              {p.aliases.slice(0, 3).map((a) => (
                <span key={a} className="pack-alias">
                  {a}
                </span>
              ))}
            </div>
          </button>
        ))}

        {/* Installing brings in a pack somebody else published; it is not the
            constructor, which writes one from templates and lives with the
            maintainer's other commands (python -m pack_kit.scaffold). */}
        <button className="pack-card pack-card-add" onClick={() => setInstalling(true)}>
          <span className="pack-add-mark">+</span>
          <span className="pack-add-title">Install a pack</span>
          <span className="pack-add-hint">from a local path, an oras:// reference or an archive URL</span>
        </button>
      </div>

      <AvailableContainers onBuilt={load} />
    </div>
  );
}

// ── Installer un pack ──────────────────────────────────────────────────
//
// One field, three kinds of source, because a pack is a directory of text files
// and there is no single place such things live. What comes back matters as much
// as whether it worked: a pack installed without a memory answers "not in
// memory" to everything, and one declaring a sandbox-leaving group is installed
// but refused at attach time. Both are said here rather than discovered later.

function InstallPack({
  onBack,
  onInstalled,
}: {
  onBack: () => void;
  onInstalled: (name: string) => void;
}) {
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<{ name: string; path: string; notes: string[] } | null>(null);

  async function submit() {
    setBusy(true);
    setErr(null);
    try {
      const r = await apiFetch("/packs/install", {
        method: "POST",
        body: JSON.stringify({ source: source.trim() }),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      setDone({ name: body.name, path: body.path, notes: body.notes || [] });
    } catch (e) {
      setErr(String(e).replace(/^Error:\s*/, ""));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="packs-page pack-detail">
      <div className="pack-detail-head">
        <button className="pack-back" onClick={onBack}>
          ← Packs
        </button>
        <h2>Install a pack</h2>
      </div>

      <p className="pack-detail-desc">
        A pack is machinery — prompts, an ontology, a memory — published by
        somebody who maintains it. Installing puts it where this deployment looks
        for packs; it does not run anything and does not ingest anything.
      </p>

      <div className="install-form">
        <label htmlFor="pack-source">Source</label>
        <input
          id="pack-source"
          value={source}
          autoFocus
          spellCheck={false}
          placeholder="/path/to/diamond_catalog"
          onChange={(e) => setSource(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && source.trim() && !busy) void submit();
          }}
        />
        <ul className="install-forms">
          <li>
            <code>/path/to/pack</code> a directory already on this machine
          </li>
          <li>
            <code>oras://registry/…/pack</code> an ORAS artifact — beside the image it
            describes, when the pack wraps one
          </li>
          <li>
            <code>https://…/pack.tar.gz</code> an archive on any HTTP server
          </li>
        </ul>
        <button
          className="btn btn-primary"
          onClick={() => void submit()}
          disabled={!source.trim() || busy}
        >
          {busy ? "Installing…" : "Install"}
        </button>
      </div>

      {err && <div className="packs-empty install-failed">Nothing was installed: {err}</div>}

      {done && (
        <div className="install-done">
          <h3>{done.name} is installed</h3>
          <p className="install-path">{done.path}</p>
          {done.notes.length > 0 && (
            <ul className="install-notes">
              {done.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
          <button className="btn btn-primary" onClick={() => onInstalled(done.name)}>
            Open it
          </button>
        </div>
      )}
    </div>
  );
}

// ── Détail d'un pack ───────────────────────────────────────────────────

function PackDetail({
  pack,
  capabilities,
  onBack,
  onLaunched,
}: {
  pack: PackSummary;
  capabilities: string[];
  onBack: () => void;
  onLaunched: (sidecarName: string) => void;
}) {
  const [panels, setPanels] = useState<PanelSpec[] | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const { startPackContainer } = useSession();
  const [launching, setLaunching] = useState(false);
  const [launchErr, setLaunchErr] = useState<string | null>(null);

  const launch = useCallback(async () => {
    setLaunching(true);
    setLaunchErr(null);
    try {
      const name = await startPackContainer(pack.name);
      // On bascule sur le Chat : le conteneur s'amarre dessous, parce qu'il sert
      // pendant la conversation et pas à côté d'elle.
      onLaunched(name);
    } catch (e) {
      setLaunchErr(String(e));
    } finally {
      setLaunching(false);
    }
  }, [pack.name, startPackContainer, onLaunched]);

  useEffect(() => {
    (async () => {
      try {
        const r = await apiFetch(`/packs/${pack.name}/panels`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const body = await r.json();
        setPanels(body.panels);
        if (body.panels.length > 0) setActive(body.panels[0].id);
      } catch (e) {
        setErr(String(e));
      }
    })();
  }, [pack.name]);

  const readOnly = capabilities.length === 1 && capabilities[0] === "read";

  return (
    <div className="packs-page pack-detail">
      <div className="pack-detail-head">
        <button className="pack-back" onClick={onBack}>
          ← Packs
        </button>
        <h2>{pack.name}</h2>
        {pack.version && <span className="pack-card-version">v{pack.version}</span>}
        <div className="header-spacer" />
        {pack.container && (
          <button className="pack-launch" onClick={launch} disabled={launching}>
            {launching ? "lancement…" : "Lancer le conteneur"}
          </button>
        )}
        <span className={`pack-caps ${readOnly ? "ro" : "rw"}`} title={capabilities.join(", ")}>
          {readOnly ? "lecture seule" : capabilities.join(" · ")}
        </span>
      </div>

      <p className="pack-detail-desc">{pack.description}</p>

      {launchErr && <div className="packs-empty">Lancement impossible : {launchErr}</div>}

      {pack.container && (
        <div className="pack-container-line">
          <span className="pack-container-label">{pack.container.runtime}</span>
          <code title={pack.container.image}>{pack.container.image.split("/").pop()}</code>
          {pack.container.code_version && <span>version {pack.container.code_version}</span>}
          {/* Le digest est ce qui distingue ce pack d'un tag `latest` : il a été
              mesuré, et il est vérifié au moment du pull. Le montrer, c'est
              montrer que l'image reçue est celle qui a été validée. */}
          {pack.container.sif_sha256 && (
            <span className="pack-digest" title={pack.container.sif_sha256}>
              digest {pack.container.sif_sha256.slice(0, 12)}…
            </span>
          )}
        </div>
      )}

      <div className="pack-tabs">
        {(panels || []).map((p) => (
          <button
            key={p.id}
            className={`pack-tab ${active === p.id ? "active" : ""}`}
            onClick={() => setActive(p.id)}
            title={p.description}
          >
            {p.label}
          </button>
        ))}
        {PLATFORM_TABS.map((t) => (
          <button key={t.id} className="pack-tab" disabled title={t.why}>
            {t.label}
            <span className="pack-tab-soon">soon</span>
          </button>
        ))}
      </div>

      {err && <div className="packs-empty">{err}</div>}
      {panels && panels.length === 0 && !err && (
        <div className="packs-empty">
          Ce pack ne déclare aucun panneau. Rien ne manque : la détection n'a
          simplement reconnu aucun composant qui sache se montrer.
        </div>
      )}

      {/* Monté une seule fois par panneau et caché quand inactif : remonter
          l'iframe redémarrerait le chargement d'une page qui met du temps à
          venir, et perdrait l'état de navigation de l'utilisateur dedans. */}
      {(panels || []).map((p) => (
        <PanelFrame
          key={p.id}
          pack={pack.name}
          panel={p}
          visible={active === p.id}
        />
      ))}
    </div>
  );
}

// ── Les conteneurs qu'un pack connaît ──────────────────────────────────
//
// Not a tab: the tabs are rendered from what the backend discovers through the
// `pack_kit.panels` entry point, and writing one here by hand would be the one
// rule this file exists to keep. This is a property of the pack, like the
// container it wraps — read from its graph by a plain SELECT, so the list costs
// no LLM call and every URL in it is exact rather than paraphrased.
//
// Empty for most packs, and silent when empty: a pack that knows no containers
// and a pack whose memory has not been filled yet look the same from here.

interface KnownContainer {
  image: string;
  slug: string;
  label: string;
  tag: string;
  mentions: number;
  /** Which catalogue packs name this image. Provenance, and what the built
   *  pack's description cites. */
  from_packs: string[];
  installed_as: string | null;
}

function AvailableContainers({ onBuilt }: { onBuilt: () => void }) {
  const [items, setItems] = useState<KnownContainer[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const r = await apiFetch("/packs/available-containers");
        if (!r.ok || cancelled) return;
        const body = await r.json();
        if (!cancelled) setItems(body.containers || []);
      } catch {
        /* the list is an offer, not a promise: its absence is not an error */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function build(item: KnownContainer) {
    setBusy(item.image);
    setErr(null);
    try {
      const r = await apiFetch("/packs/from-container", {
        method: "POST",
        body: JSON.stringify({
          image: item.image,
          label: item.label || item.slug,
          from_pack: item.from_packs[0] || "",
        }),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
      // Refresh both lists: the new pack belongs in the grid, and this row must
      // stop offering to build what now exists.
      setItems((rows) =>
        (rows || []).map((row) =>
          row.image === item.image ? { ...row, installed_as: body.name } : row,
        ),
      );
      onBuilt();
    } catch (e) {
      setErr(String(e).replace(/^Error:\s*/, ""));
    } finally {
      setBusy(null);
    }
  }

  if (!items || items.length === 0) return null;

  return (
    <section className="known-containers">
      <h3>
        Available to install
        <span className="known-count">{items.length}</span>
      </h3>
      <p className="known-note">
        Read from the catalogues your packs carry, exactly as ingested — no model
        was asked, so every reference is the one its publisher documents.
        Building one writes a pack around the image: the container, a generic
        agent, and an empty memory. It can run the code; it does not yet know how
        to use it.
      </p>
      {err && <div className="packs-empty install-failed">{err}</div>}
      <ul>
        {items.map((item) => (
          <li key={item.image} className={item.installed_as ? "known-row installed" : "known-row"}>
            <span className="known-name" title={item.from_packs.join(", ")}>
              {item.label || item.slug}
            </span>
            <code className="known-image" title={item.image}>
              {item.slug}
              {item.tag && <span className="known-tag">:{item.tag}</span>}
            </code>
            {item.installed_as ? (
              <span className="known-state">installed as {item.installed_as}</span>
            ) : (
              <button
                className="chip-btn start"
                onClick={() => void build(item)}
                disabled={busy !== null}
                title="Build a pack around this image: container, generic agent, empty memory"
              >
                {busy === item.image ? "building…" : "build a pack"}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

// ── Un panneau ─────────────────────────────────────────────────────────

function PanelFrame({
  pack,
  panel,
  visible,
}: {
  pack: string;
  panel: PanelSpec;
  visible: boolean;
}) {
  const [state, setState] = useState<"idle" | "starting" | "ready" | "failed">("idle");
  const [err, setErr] = useState<string | null>(null);

  const open = useCallback(async () => {
    setState("starting");
    setErr(null);
    try {
      // POST /open porte le jeton en en-tête et pose le cookie que l'iframe
      // enverra ensuite toute seule : une iframe ne peut pas fixer d'en-tête,
      // ni ses sous-requêtes. Il faut donc que ce tour-ci ait lieu avant elle.
      const r = await apiFetch(`/packs/${pack}/panels/${panel.id}/open`, { method: "POST" });
      if (!r.ok) throw new Error((await r.text()) || `HTTP ${r.status}`);
      setState("ready");
    } catch (e) {
      setErr(String(e));
      setState("failed");
    }
  }, [pack, panel.id]);

  // Démarrage à la première fois qu'on regarde ce panneau, pas au montage :
  // un pack a plusieurs onglets et rien ne justifie de lancer un serveur de
  // mémoire pour un onglet que personne n'a ouvert.
  useEffect(() => {
    if (visible && state === "idle") open();
  }, [visible, state, open]);

  if (!visible) return null;

  if (state === "starting" || state === "idle") {
    return (
      <div className="panel-status">
        <span className="panel-spinner" />
        démarrage de « {panel.label} »… le serveur charge ses modèles, cela prend
        quelques dizaines de secondes la première fois.
      </div>
    );
  }

  if (state === "failed") {
    return (
      <div className="panel-status failed">
        <p>« {panel.label} » n'a pas démarré.</p>
        <pre>{err}</pre>
        <button className="pack-back" onClick={open}>
          réessayer
        </button>
      </div>
    );
  }

  return (
    <iframe
      className="panel-frame"
      src={`/api${panel.url}`}
      title={`${pack} — ${panel.label}`}
      // Le panneau vient d'une bibliothèque du kit, pas de l'utilisateur :
      // allow-same-origin lui donne accès à ses propres cookies et à son
      // stockage, ce dont il a besoin pour parler à son serveur au travers du
      // proxy. Du HTML fourni par un utilisateur passerait par HtmlFrame.
      sandbox="allow-scripts allow-forms allow-popups allow-same-origin allow-downloads"
    />
  );
}
