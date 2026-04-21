export function Fallback({
  size,
  filename,
}: {
  size: number;
  filename: string;
}) {
  return (
    <div className="renderer-fallback">
      <div className="fallback-icon">?</div>
      <div className="fallback-name">{filename}</div>
      <div className="fallback-meta">
        {formatSize(size)} — aucun aperçu disponible pour ce type de fichier
      </div>
    </div>
  );
}

function formatSize(n: number): string {
  if (n < 1024) return `${n} o`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} Kio`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} Mio`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} Gio`;
}
