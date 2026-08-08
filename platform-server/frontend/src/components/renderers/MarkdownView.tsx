import { useEffect, useMemo, useRef, useState } from "react";
import { marked } from "marked";
import DOMPurify from "dompurify";
import { apiFetch } from "../../auth";
import { useSession } from "../../session";
import { TextEditor } from "./TextEditor";

/* Un markdown se lit rendu et se relit brut : un rapport produit par un pack
   veut ses titres et ses tableaux, un gabarit de prompt veut ses caractères.
   D'où les deux modes sur le même fichier plutôt qu'un choix à la place de
   l'utilisateur.
   Le HTML sort de `marked` et passe par DOMPurify : le contenu vient du
   workspace, donc d'un agent, et il est injecté dans notre propre origine. */

function dirOf(path: string): string {
  const i = path.lastIndexOf("/");
  return i < 0 ? "" : path.slice(0, i);
}

/** `figs/e.png` vu depuis `runs/report.md` → `runs/figs/e.png`. */
function resolvePath(dir: string, rel: string): string {
  const out: string[] = [];
  for (const part of (dir ? dir.split("/") : []).concat(rel.split("/"))) {
    if (!part || part === ".") continue;
    if (part === "..") out.pop();
    else out.push(part);
  }
  return out.join("/");
}

/** Un schéma (`http:`, `data:`, `mailto:`) ou un protocol-relative. */
function isExternal(href: string): boolean {
  return /^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith("//");
}

export function MarkdownView({
  text,
  filename,
  path,
  onOpenPath,
}: {
  text: string;
  filename: string;
  path: string;
  onOpenPath?: (path: string, name: string) => void;
}) {
  const { session } = useSession();
  const [source, setSource] = useState(false);
  const hostRef = useRef<HTMLDivElement>(null);

  const html = useMemo(
    () => DOMPurify.sanitize(marked.parse(text, { async: false, gfm: true })),
    [text],
  );

  /* Les images relatives ne sont pas adressables telles quelles : le fichier
     est servi par une route authentifiée au jeton, qu'un `<img src>` ne peut
     pas porter. On les charge donc par `apiFetch` et on échange la source
     contre une URL d'objet. */
  useEffect(() => {
    const host = hostRef.current;
    if (!host || !session) return;
    let cancel = false;
    const urls: string[] = [];
    const dir = dirOf(path);

    host.querySelectorAll("a[href]").forEach((a) => {
      if (isExternal(a.getAttribute("href") ?? "")) {
        a.setAttribute("target", "_blank");
        a.setAttribute("rel", "noopener noreferrer");
      }
    });

    for (const img of Array.from(host.querySelectorAll("img"))) {
      const src = img.getAttribute("src") ?? "";
      if (!src || isExternal(src)) continue;
      const target = resolvePath(dir, src);
      void (async () => {
        try {
          const r = await apiFetch(
            `/sessions/${session.session_id}/workspace/file?path=${encodeURIComponent(target)}`,
          );
          if (!r.ok) throw new Error(await r.text());
          const url = URL.createObjectURL(await r.blob());
          if (cancel) {
            URL.revokeObjectURL(url);
            return;
          }
          urls.push(url);
          img.setAttribute("src", url);
        } catch {
          img.removeAttribute("src");
          img.classList.add("md-img-missing");
          img.setAttribute("alt", `${target} — introuvable`);
        }
      })();
    }

    return () => {
      cancel = true;
      urls.forEach(URL.revokeObjectURL);
    };
  }, [html, source, session, path]);

  /* Un lien relatif navigerait l'application entière hors de sa route et
     détruirait la vue de session : on l'intercepte toujours, qu'il y ait un
     fichier à ouvrir derrière ou non. */
  function onClick(e: React.MouseEvent) {
    const a = (e.target as HTMLElement).closest("a");
    if (!a) return;
    const href = a.getAttribute("href") ?? "";
    if (!href || href.startsWith("#") || isExternal(href)) return;
    e.preventDefault();
    if (!onOpenPath) return;
    const target = resolvePath(dirOf(path), href.split(/[?#]/)[0]);
    onOpenPath(target, target.split("/").pop() || target);
  }

  return (
    <div className="renderer-markdown">
      <div className="md-bar">
        <button
          className={`chip-btn ${source ? "" : "on"}`}
          onClick={() => setSource(false)}
        >
          rendu
        </button>
        <button
          className={`chip-btn ${source ? "on" : ""}`}
          onClick={() => setSource(true)}
        >
          source
        </button>
      </div>
      {source ? (
        <div className="md-source">
          <TextEditor text={text} filename={filename} />
        </div>
      ) : (
        <div className="md-scroll" onClick={onClick}>
          <div
            ref={hostRef}
            className="md"
            dangerouslySetInnerHTML={{ __html: html }}
          />
        </div>
      )}
    </div>
  );
}
