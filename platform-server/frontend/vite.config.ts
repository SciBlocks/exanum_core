import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// EXANUM_THIN=1 or server (scripts/dev.sh): the gateway is the daemon's, on a
// machine the browser cannot reach; the server's relay carries /web there, as it
// carries /api. On a single host the page talks to the gateway directly.
const thin = ["1", "server"].includes(process.env.EXANUM_THIN ?? "0");
const webTarget = thin ? "http://127.0.0.1:8000" : "http://127.0.0.1:9000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        // A terminal's socket, behind the thin server (/api/pty/…).
        ws: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      // Web sidecars (iframes) — routed through the frontend origin so
      // the gateway's SameSite=Lax cookie survives across iframe requests.
      "/web": {
        target: webTarget,
        changeOrigin: true,
        ws: true,
      },
    },
  },
});
