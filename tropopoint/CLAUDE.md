# FirnDB

Desktop radar app (Tauri, `frontend/src-tauri/`; see `DESKTOP.md`): a FastAPI backend
(`backend/`) that renders NEXRAD Level II volumes into map tiles and runs as a sidecar,
and a statically exported Next.js frontend (`frontend/`) that presents them on a MapLibre
map. There is no server-side Next.js code (no route handlers, middleware or headers).

## Design

Read `DESIGN.md` before making any design or UI change — markup, CSS, layout, color,
typography, spacing, or component structure. It is the source of truth for the visual
system; use its tokens rather than literal values, and respect its screen-region and
z-index rules so overlays cannot collide. If a change genuinely needs something the system
does not cover, add it to `DESIGN.md` in the same commit rather than diverging from it.
