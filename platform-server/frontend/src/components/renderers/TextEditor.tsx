import { lazy, Suspense } from "react";

const Monaco = lazy(() =>
  import("@monaco-editor/react").then((m) => ({ default: m.default })),
);

const EXT_TO_LANG: Record<string, string> = {
  py: "python",
  ts: "typescript",
  tsx: "typescript",
  js: "javascript",
  jsx: "javascript",
  json: "json",
  yaml: "yaml",
  yml: "yaml",
  toml: "ini",
  ini: "ini",
  cfg: "ini",
  md: "markdown",
  html: "html",
  xml: "xml",
  css: "css",
  sh: "shell",
  bash: "shell",
  log: "log",
};

function pickLanguage(filename: string): string {
  const ext = filename.split(".").pop()?.toLowerCase() ?? "";
  return EXT_TO_LANG[ext] ?? "plaintext";
}

export function TextEditor({ text, filename }: { text: string; filename: string }) {
  return (
    <div className="renderer-text">
      <Suspense fallback={<div className="renderer-loading">chargement de l'éditeur…</div>}>
        <Monaco
          height="100%"
          language={pickLanguage(filename)}
          value={text}
          theme="vs"
          options={{
            readOnly: true,
            minimap: { enabled: false },
            scrollBeyondLastLine: false,
            fontFamily: "'DM Mono', ui-monospace, monospace",
            fontSize: 13,
            lineNumbers: "on",
            wordWrap: "on",
          }}
        />
      </Suspense>
    </div>
  );
}
