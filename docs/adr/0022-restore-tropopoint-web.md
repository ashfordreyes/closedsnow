# ADR-0022: Restore the Tropopoint web app
- Date: 2026-12-03
- Status: superseded by ADR-0036
- Context: Closed Snow runs in the browser. Its bundled Tropopoint snapshot came from the commit that converted Tropopoint to a Tauri desktop app.
- Decision: Replace `tropopoint/` with upstream commit `2f5b4986e09a53ec66581efb04ddb8a78b998e51`, the immediate parent of the Tauri rewrite. Keep the tooling exclusions from ADR-0020.
- Alternatives: Keeping the desktop snapshot would require adapting its desktop backend and static frontend for web hosting.
- Consequences: Tropopoint runs as Next.js and FastAPI services. The Closed Snow Vite development and preview proxy sends the backend's shared secret using `RADAR_API_SECRET`, which defaults to `local-dev` for local use. A deployed Closed Snow radar page needs a server-side proxy with the same secret.
