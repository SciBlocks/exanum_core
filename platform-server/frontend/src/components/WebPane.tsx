import { useEffect, useState } from "react";
import { getToken } from "../auth";

type Props = {
  webUrl: string;
  label: string;
  visible: boolean;
};

export function WebPane({ webUrl, label, visible }: Props) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const token = await getToken();
      if (cancelled) return;
      // Token is consumed once by the gateway: it verifies, sets an HttpOnly
      // cookie scoped to this sidecar's path, then redirects to the clean URL.
      const sep = webUrl.includes("?") ? "&" : "?";
      setSrc(`${webUrl}${sep}bigdft_token=${encodeURIComponent(token)}`);
    })();
    return () => {
      cancelled = true;
    };
  }, [webUrl]);

  if (!src) {
    return (
      <div
        className="web-pane-empty"
        style={{ display: visible ? "flex" : "none" }}
      >
        chargement de {label}…
      </div>
    );
  }

  return (
    <iframe
      className="web-pane-iframe"
      src={src}
      // allow-same-origin is required so the embedded app can access its own
      // cookies, storage, and open WebSockets on the gateway origin. Trusted
      // sidecar only — user-provided HTML should use the stricter HtmlFrame.
      sandbox="allow-scripts allow-forms allow-popups allow-same-origin allow-downloads"
      title={label}
      style={{ display: visible ? "block" : "none" }}
    />
  );
}
