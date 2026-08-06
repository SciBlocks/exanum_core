// Le conteneur d'un pack, amarré sous le chat.
//
// Pourquoi sous le chat plutôt que dans un onglet à lui : un conteneur est une
// chose qu'on utilise *pendant* qu'on parle. L'agent dit quoi lancer, on lance,
// on lui rend le résultat. C'est une relation différente de celle qu'on a avec
// le panneau mémoire d'un pack, qui est un endroit où l'on *va* inspecter — et
// deux relations différentes ne vont pas dans le même emplacement.
//
// Rien n'est réimplémenté ici : `PtyPane` et `WebPane` sont ceux de l'onglet
// Terminal. Ce composant ne fait que choisir lequel montrer et l'encadrer.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSession } from "../session";
import { PtyPane, type PtyTarget } from "./Terminal";
import { WebPane } from "./WebPane";

// Hauteurs de départ. « Petit » laisse la conversation lisible au-dessus,
// « grand » donne la place de travailler dans le conteneur sans quitter le chat.
const SMALL_H = 260;
const LARGE_FRACTION = 0.72;
const MIN_H = 140;
const STORAGE_KEY = "bigdft.dockedHeight";

function largeHeight() {
  return Math.round(window.innerHeight * LARGE_FRACTION);
}

export function DockedContainer({
  sidecarName,
  onClose,
}: {
  sidecarName: string;
  onClose: () => void;
}) {
  const { sidecars, stopSidecar } = useSession();
  const sidecar = sidecars.find((s) => s.sidecar_name === sidecarName);

  // Hauteur en pixels plutôt qu'en fraction : c'est ce qu'une poignée manipule,
  // et ça évite que le conteneur reprenne sa taille au moindre re-rendu.
  const [height, setHeight] = useState<number>(() => {
    const saved = Number(localStorage.getItem(STORAGE_KEY));
    return saved >= MIN_H ? saved : SMALL_H;
  });
  const dragRef = useRef<{ y: number; h: number } | null>(null);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, String(height));
  }, [height]);

  const clamp = useCallback(
    (h: number) => Math.max(MIN_H, Math.min(h, window.innerHeight - 160)),
    [],
  );

  // Les écouteurs vivent sur window pendant le glissé : le curseur sort de la
  // poignée dès qu'on va vite, et un handler posé sur elle perdrait le geste.
  const onDragStart = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      dragRef.current = { y: e.clientY, h: height };
      const onMove = (ev: MouseEvent) => {
        if (!dragRef.current) return;
        setHeight(clamp(dragRef.current.h + (dragRef.current.y - ev.clientY)));
      };
      const onUp = () => {
        dragRef.current = null;
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        document.body.style.userSelect = "";
      };
      document.body.style.userSelect = "none";
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    },
    [height, clamp],
  );

  const isLarge = height > largeHeight() - 60;
  const toggleSize = () => setHeight(clamp(isLarge ? SMALL_H : largeHeight()));

  const ptyTarget = useMemo<PtyTarget | null>(() => {
    if (!sidecar?.pty_ws_url) return null;
    return {
      id: `docked-${sidecarName}`,
      kind: "pty",
      label: sidecarName,
      ptyUrl: sidecar.pty_ws_url,
      isShell: false,
      sidecarName,
    };
  }, [sidecar, sidecarName]);

  if (!sidecar) {
    return (
      <div className="docked-container" style={{ height }}>
        <div className="docked-resize" onMouseDown={onDragStart} />
        <div className="docked-bar">
          <span className="docked-name">{sidecarName}</span>
          <span className="docked-state">démarrage…</span>
          <span className="header-spacer" />
          <button className="docked-btn" onClick={onClose}>
            ✕
          </button>
        </div>
        <div className="docked-body docked-waiting">
          le conteneur est en cours de préparation — le premier lancement tire
          l'image, ce qui peut être long.
        </div>
      </div>
    );
  }

  const pulling = sidecar.status === "pulling";

  return (
    <div className="docked-container" style={{ height }}>
      {/* Poignée sur le bord haut : on tire vers le haut pour agrandir. */}
      <div
        className="docked-resize"
        onMouseDown={onDragStart}
        onDoubleClick={toggleSize}
        title="glisser pour redimensionner — double-clic pour basculer"
      />
      <div className="docked-bar">
        <span className="docked-name">{sidecar.sidecar_name}</span>
        <span className={`docked-state ${pulling ? "pulling" : "running"}`}>
          {pulling ? "téléchargement de l'image…" : sidecar.status}
        </span>
        <span className="docked-image" title={sidecar.image}>
          {sidecar.image.split("/").pop()}
        </span>
        <span className="header-spacer" />
        <button
          className="docked-btn"
          title={isLarge ? "réduire" : "agrandir"}
          onClick={toggleSize}
        >
          {isLarge ? "▾ réduire" : "▴ agrandir"}
        </button>
        <button
          className="docked-btn"
          title="arrêter le conteneur"
          onClick={async () => {
            await stopSidecar(sidecar.sidecar_name).catch(() => undefined);
            onClose();
          }}
        >
          arrêter
        </button>
        <button className="docked-btn" title="masquer" onClick={onClose}>
          ✕
        </button>
      </div>

      <div className="docked-body">
        {pulling ? (
          <div className="docked-waiting">
            téléchargement en cours. La vue s'ouvrira dès que l'image sera là.
          </div>
        ) : sidecar.web_proxy_url ? (
          <WebPane
            webUrl={sidecar.web_proxy_url}
            label={sidecar.sidecar_name}
            visible
          />
        ) : ptyTarget ? (
          <PtyPane target={ptyTarget} visible />
        ) : (
          <div className="docked-waiting">
            ce conteneur n'expose ni terminal ni interface web.
          </div>
        )}
      </div>
    </div>
  );
}
