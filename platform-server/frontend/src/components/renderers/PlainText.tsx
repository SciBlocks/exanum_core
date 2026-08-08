import { useMemo, useState } from "react";

/* Le texte sans forme — un `.log`, un `.out`, une sortie d'erreur — n'a rien à
   gagner à Monaco : pas de langage à colorer, et l'éditeur monte lentement
   pour des fichiers qui, eux, sont gros. Un `<pre>` suffit et reste lisible à
   plusieurs milliers de lignes.
   Le retour à la ligne est un choix : une trace d'erreur se lit repliée, une
   sortie en colonnes se lit alignée. */

export function PlainText({ text }: { text: string }) {
  const [wrap, setWrap] = useState(false);
  const lines = useMemo(
    () => (text.length === 0 ? 0 : text.replace(/\n$/, "").split("\n").length),
    [text],
  );

  return (
    <div className="renderer-plain">
      <div className="plain-bar">
        <span className="plain-meta">{lines} lignes</span>
        <button
          className={`chip-btn ${wrap ? "on" : ""}`}
          onClick={() => setWrap((w) => !w)}
          title="retour à la ligne"
        >
          retour à la ligne
        </button>
      </div>
      <pre className={`plain-pre ${wrap ? "wrap" : ""}`}>{text}</pre>
    </div>
  );
}
