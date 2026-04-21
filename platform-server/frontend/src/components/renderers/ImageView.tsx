import { useEffect, useState } from "react";

export function ImageView({ blob, filename }: { blob: Blob; filename: string }) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    const u = URL.createObjectURL(blob);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [blob]);

  if (!url) return null;
  return (
    <div className="renderer-image">
      <img src={url} alt={filename} />
    </div>
  );
}
