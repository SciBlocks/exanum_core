import { useEffect, useRef } from "react";
import * as $3Dmol from "3dmol";

const EXT_TO_FORMAT: Record<string, string> = {
  xyz: "xyz",
  cif: "cif",
  pdb: "pdb",
  sdf: "sdf",
  mol2: "mol2",
};

export function Mol3D({ text, filename }: { text: string; filename: string }) {
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!hostRef.current) return;
    const ext = filename.split(".").pop()?.toLowerCase() ?? "";
    const format = EXT_TO_FORMAT[ext] ?? "xyz";

    const viewer = ($3Dmol as any).createViewer(hostRef.current, {
      backgroundColor: "white",
    });
    try {
      viewer.addModel(text, format);
      viewer.setStyle({}, { stick: { radius: 0.15 }, sphere: { scale: 0.25 } });
      viewer.zoomTo();
      viewer.render();
    } catch (err) {
      console.error("3Dmol render failed", err);
    }

    return () => {
      try {
        viewer.clear();
      } catch {
        /* noop */
      }
    };
  }, [text, filename]);

  return <div ref={hostRef} className="renderer-mol3d" />;
}
