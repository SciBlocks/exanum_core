import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../auth";
import { useSession } from "../session";
import { FileTree } from "./FileTree";
import { Mol3D } from "./renderers/Mol3D";
import { TextEditor } from "./renderers/TextEditor";
import { CsvTable } from "./renderers/CsvTable";
import { HtmlFrame } from "./renderers/HtmlFrame";
import { ImageView } from "./renderers/ImageView";
import { Fallback } from "./renderers/Fallback";
import { MarkdownView } from "./renderers/MarkdownView";
import { PlainText } from "./renderers/PlainText";

type Kind =
  | "mol3d"
  | "markdown"
  | "plain"
  | "text"
  | "csv"
  | "html"
  | "image"
  | "fallback";

/* Trois familles de texte, trois lectures : le markdown se rend, le texte sans
   forme se déroule, le code se colore. Monaco n'est gardé que pour la dernière
   — c'est le seul cas où il apporte quelque chose. */
const MD_EXT = new Set(["md", "markdown", "mdown", "mkd"]);
const PLAIN_EXT = new Set(["txt", "text", "log", "out", "err", "dat"]);
const TEXT_EXT = new Set([
  "py", "yaml", "yml", "json", "toml", "ini", "cfg",
  "sh", "bash", "js", "ts", "tsx", "jsx",
  "html", "htm", "css", "xml",
]);
const MOL_EXT = new Set(["xyz", "cif", "pdb", "sdf", "mol2"]);
const CSV_EXT = new Set(["csv", "tsv"]);
const IMG_EXT = new Set(["png", "jpg", "jpeg", "gif", "svg", "webp", "bmp"]);

function pickKind(name: string): Kind {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (MD_EXT.has(ext)) return "markdown";
  if (MOL_EXT.has(ext)) return "mol3d";
  if (CSV_EXT.has(ext)) return "csv";
  if (ext === "html" || ext === "htm") return "html";
  if (IMG_EXT.has(ext)) return "image";
  if (PLAIN_EXT.has(ext)) return "plain";
  if (TEXT_EXT.has(ext)) return "text";
  return "fallback";
}

type Loaded = {
  path: string;
  name: string;
  kind: Kind;
  text?: string;
  blob?: Blob;
  size: number;
  truncated: boolean;
};

export function Workspace() {
  const { session, loading, error } = useSession();
  const [selected, setSelected] = useState<{ path: string; name: string } | null>(null);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [fileErr, setFileErr] = useState<string | null>(null);
  const [fileLoading, setFileLoading] = useState(false);

  const onSelect = useCallback((path: string, name: string) => {
    setSelected({ path, name });
  }, []);

  useEffect(() => {
    if (!session || !selected) return;
    let cancel = false;
    (async () => {
      setFileLoading(true);
      setFileErr(null);
      setLoaded(null);
      try {
        const kind = pickKind(selected.name);
        const r = await apiFetch(
          `/sessions/${session.session_id}/workspace/file?path=${encodeURIComponent(selected.path)}`,
        );
        if (!r.ok) throw new Error(await r.text());
        const size = Number(r.headers.get("x-file-size") ?? "0");
        const truncated = r.headers.get("x-file-truncated") === "1";
        const result: Loaded = { ...selected, kind, size, truncated };
        if (kind === "image") {
          result.blob = await r.blob();
        } else {
          result.text = await r.text();
        }
        if (!cancel) setLoaded(result);
      } catch (e) {
        if (!cancel) setFileErr(String(e));
      } finally {
        if (!cancel) setFileLoading(false);
      }
    })();
    return () => {
      cancel = true;
    };
  }, [session, selected]);

  if (loading) {
    return (
      <>
        <div className="panel-title">Workspace</div>
        <div className="workspace-panel">démarrage de la session…</div>
      </>
    );
  }
  if (error || !session) {
    return (
      <>
        <div className="panel-title">Workspace</div>
        <div className="alert error">{error ?? "pas de session active"}</div>
      </>
    );
  }

  return (
    <>
      <div className="panel-title">Workspace</div>
      <section className="workspace-panel">
        <aside className="workspace-tree">
          <FileTree onSelect={onSelect} />
        </aside>
        <div className="workspace-viewer">
          {!selected && (
            <div className="viewer-empty">
              Sélectionnez un fichier à gauche pour l'ouvrir.
            </div>
          )}
          {fileErr && <div className="alert error">{fileErr}</div>}
          {fileLoading && (
            <div className="viewer-empty">chargement de {selected?.name}…</div>
          )}
          {loaded && !fileLoading && (
            <div className="viewer-content">
              <div className="viewer-bar">
                <span className="viewer-name">{loaded.name}</span>
                <span className="viewer-meta">
                  {loaded.size} o · {loaded.kind}
                  {loaded.truncated && " · tronqué"}
                </span>
              </div>
              <div className="viewer-body">{renderKind(loaded, onSelect)}</div>
            </div>
          )}
        </div>
      </section>
    </>
  );
}

function renderKind(l: Loaded, onOpenPath: (path: string, name: string) => void) {
  if (l.kind === "image" && l.blob)
    return <ImageView blob={l.blob} filename={l.name} />;
  if (l.kind === "markdown" && l.text !== undefined)
    return (
      <MarkdownView
        text={l.text}
        filename={l.name}
        path={l.path}
        onOpenPath={onOpenPath}
      />
    );
  if (l.kind === "plain" && l.text !== undefined)
    return <PlainText text={l.text} />;
  if (l.kind === "mol3d" && l.text !== undefined)
    return <Mol3D text={l.text} filename={l.name} />;
  if (l.kind === "csv" && l.text !== undefined)
    return <CsvTable text={l.text} filename={l.name} />;
  if (l.kind === "html" && l.text !== undefined)
    return <HtmlFrame text={l.text} />;
  if (l.kind === "text" && l.text !== undefined)
    return <TextEditor text={l.text} filename={l.name} />;
  return <Fallback size={l.size} filename={l.name} />;
}
