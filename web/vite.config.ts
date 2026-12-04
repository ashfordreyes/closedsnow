import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const __dirname = dirname(fileURLToPath(import.meta.url));

// The radar backend (tropopoint/backend, FastAPI) listens on 127.0.0.1:8000 by default.
const radarBackend = process.env.RADAR_BACKEND ?? "http://127.0.0.1:8000";
const radarApiSecret = process.env.RADAR_API_SECRET ?? "local-dev";
const radarProxy = {
  "/v1": {
    target: radarBackend,
    changeOrigin: true,
    headers: { "x-radar-api-secret": radarApiSecret },
  },
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  css: {
    preprocessorOptions: {
      // USWDS packages import each other by bare name (`uswds-core`).
      scss: { loadPaths: [resolve(__dirname, "node_modules/@uswds/uswds/packages")], quietDeps: true },
    },
  },
  build: {
    rollupOptions: { input: { main: resolve(__dirname, "index.html"), radar: resolve(__dirname, "radar/index.html") } },
  },
  server: { proxy: radarProxy },
  preview: { proxy: radarProxy },
});
