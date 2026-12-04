import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Dev and preview proxies. The radar secret stays here, server-side: never put it in a VITE_* variable.
//   /v1  -> Storm Watch radar backend (tropopoint/backend, FastAPI)
//   /api -> chat guide: the mock (bin/mock_guide.py) now, the real api/ later, on the same port
const radarBackend = process.env.RADAR_BACKEND ?? "http://127.0.0.1:8000";
const radarApiSecret = process.env.RADAR_API_SECRET ?? "local-dev";
const chatBackend = process.env.CHAT_BACKEND ?? "http://127.0.0.1:8100";

const proxy = {
  "/v1": { target: radarBackend, changeOrigin: true, headers: { "x-radar-api-secret": radarApiSecret } },
  "/api": { target: chatBackend, changeOrigin: true },
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy },
  preview: { proxy },
});
