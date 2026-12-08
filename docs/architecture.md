# Architecture (ADR-0036)

One repo, one folder per component. Components do not import each other; they use HTTP or files whose shape is a schema in `contracts/`.

| Component | Purpose | Language | Entry point | Port | Test command | Reads / writes | Container |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `web/` | Dashboard (`/`: radar map with the guide chat docked, ADR-0045), about page, login | TypeScript, React, Vite | `npm run dev` / built `dist/` | 5173 dev | `npm test` | calls `/api/*`, `/v1/*` | built into the gateway image |
| `api/` | Guide harness (agent loop, tools, number check) | Python 3.12, FastAPI, Pydantic AI | `uvicorn guide.app:app_factory --factory` | 8100 | `uv run pytest -q` | reads `datasets/`, `observations/` (later); writes guide log (turns and answer ratings, ADR-0049) | `api/Containerfile` |
| `radar/` | NEXRAD, MRMS, GOES, NWS tile and data server | Python 3.12, FastAPI | `uvicorn app.main:app` | 8000 | `uv run pytest -q` | public data over HTTP/S3; writes cache | `radar/Containerfile` |
| `vision/` | Webcam pipeline: capture to predict | Python 3.12, TF/Keras | `snowmaking` CLI | none | `uv run pytest -q` | writes the vision data root, `observations/latest.json` | `vision/Containerfile` (timer jobs) |
| `forecast/` | Temperature forecast data prep | Python 3.12 | `scripts/download_hrrr.py` | none | none yet | writes `datasets/hrrr/` | none |
| `contracts/` | JSON Schemas between components | JSON Schema | n/a | n/a | `closedsnow check` | n/a | n/a |
| `deploy/` | Quadlets, gateway (Caddy), backup | Podman, systemd | `closedsnow deploy` | gateway 8080 (loopback) | `closedsnow deploy --dry-run` | n/a | gateway image |
| `bin/` | `closedsnow` CLI, mock guide | Python (stdlib) | `bin/closedsnow` | n/a | `closedsnow check` | n/a | n/a |

## Request flow

- Browser, then Cloudflare, then `cloudflared` (outbound tunnel), then the gateway (Caddy, `127.0.0.1:8080`).
- The gateway serves the built web files, sends `/api/*` to the guide, and sends `/v1/*` to radar with the secret header added there.
- The guide verifies the Firebase token, runs the tools, and streams the answer.

## Vision flow

- A systemd timer ticks every 5 minutes and runs `capture` then `observe`; each camera is due at a random 10-20 minute gap, day and night (ADR-0043, ADR-0044): frames go to `raw/`, checks and the promoted model (or none) write `observations/latest.json`. On a dev PC, `snowmaking capture on`/`off` runs capture alone as a 1-minute systemd user timer (ADR-0050).
- The guide will read that file read-only (`check_webcam`, a follow-up). Training happens on Colab, off the host.

Development: `closedsnow start dev` (mock guide, radar, Vite). Production: `deploy/README.md`. Design source of truth: the Miro board (`docs/miro-board.md`).
