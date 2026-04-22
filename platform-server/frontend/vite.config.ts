import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      // Web sidecars (iframes) — routed through the frontend origin so
      // the gateway's SameSite=Lax cookie survives across iframe requests.
      "/web": {
        target: "http://127.0.0.1:9000",
        changeOrigin: true,
        ws: true,
      },
    },
  },
});
