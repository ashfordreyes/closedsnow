# ClosedSnow

Open source under the [MIT License](LICENSE).

## Prompt Log

Every prompt and agent reply is logged on each contributor's own machine, in `docs/conversations/prompts.md` (then `prompts1.md`, `prompts2.md`, ...). The logs are gitignored and never committed, so your prompts stay private by default (ADR-0058). Claude Code and Codex log automatically through hooks; see AGENTS.md section 1.

## What the app is

**A ski guide you can chat with, for Massanutten and Wintergreen (Virginia), that shows its proof.**

You tell it the kind of day you want: groomers or bumps, park, how much ice you can stand, which day. It checks live data first, then answers in a few sentences. The answer includes the numbers it used and, when it checked one, the webcam photo.

## Why

On your home mountain, local knowledge beats every forecast app. Most skiers only visit a few times a season, so they never build that knowledge. Today's tools don't fill the gap:

- Forecasts cover a grid box, not a trail.
- Snow reports give plain numbers. They rarely say "skip that side today."
- Webcams exist, but you need local knowledge to know which one to check and what you're looking at.

ClosedSnow supplies that local knowledge in a conversation, and every claim it makes can be checked.

## Goals

1. **Answers you can trust.** Every number in an answer must come from a tool result in the same turn. Code checks this before you see the answer. The model is never allowed to invent a figure.
2. **Show the proof.** Attach the webcam image, say what was *not* checked, and date the local notes it quotes.
3. **Hyperlocal data.** Forecasts trained on the resort's own weather station, not just a regional model.
4. **Free and open.** Free to use, with an open API. It runs on a home PC using free public data only.

## What you see

One dashboard. A live weather map fills the screen, and the guide chat sits beside it.

- **Map:** radar (NEXRAD, MRMS), GOES satellite, NWS alerts, SPC outlooks, CAPE, snow squalls and more. It's public, no sign-in needed.
- **Guide chat:** needs a sign-in. The guide can also move the map for you, for example jumping to a resort, picking the nearest radar or turning a layer on.

## How it works

```
Browser ─► Cloudflare ─► gateway (Caddy) ─┬─► web app (React)
                                          ├─► /api/*  guide (AI agent + tools)
                                          └─► /v1/*   radar (map tiles & weather data)

Webcam pipeline (every 5 min) ─► latest observation ─► guide reads it
Station history + NOAA HRRR   ─► forecast model    ─► guide reads it (planned)
```

When you ask the guide something:

1. The AI model picks one to three tools (current conditions, webcam check, forecast, notes...).
2. The tools return typed results.
3. The model writes a short answer using only those results.
4. Code checks every number against the results. If a check fails, the model gets one retry, then a safe fallback answer is shown.

## Stack diagram

The full design, exported from the [Miro board](https://miro.com/app/board/uXjVEKyAdio=/). The board is the source of truth. This image is re-exported whenever the board changes (`docs/miro-export.py`, ADR-0056). Tag colors show how well I understand each part (key at the top of the diagram).

[![ClosedSnow stack diagram](docs/miro-board.png)](docs/miro-board.png)

## The pieces

Each folder is a separate component. Components talk over HTTP or shared files. They never import each other's code.

| Folder | What it is | Built with |
| --- | --- | --- |
| `web/` | The dashboard: map, guide chat, about page, login | React, TypeScript, Tailwind, Vite |
| `api/` | The guide: AI agent loop, tools, number check | Python, FastAPI, Pydantic AI, MCP |
| `radar/` | Map tile and weather data server | Python, FastAPI |
| `vision/` | Webcam pipeline: capture frames, label them, train, predict "is snowmaking running?" | Python, TensorFlow/Keras |
| `forecast/` | Temperature forecast for the resort's base and summit, 1–24 h ahead | Python, NOAA HRRR, LightGBM (planned) |
| `contracts/` | JSON Schemas that define what components send each other | JSON Schema |
| `deploy/` | Self-hosting setup: containers, gateway, tunnel, backups | Podman, systemd, Caddy, Cloudflare Tunnel |
| `bin/` | The `closedsnow` command-line tool, plus a mock guide for local development | Python |

## Where it stands

| Area | Status |
| --- | --- |
| Dashboard with map and docked chat | Working |
| Guide harness with number check, sign-in, request limits | Working |
| Guide tools: current conditions, webcam check, map control | Working. Conditions come from saved station history, not a live feed yet |
| Webcam pipeline | All stages built. Waiting on a confirmed webcam feed and labeled images; no trained model yet |
| Forecast model | Data prep started (station history, HRRR download) |
| Guide tools: forecast, cloud map, satellite true-color, local notes search | Planned |
| Self-hosted deployment | Config written, not yet live |

## Run it locally

Prerequisites: Node.js with npm, [uv](https://docs.astral.sh/uv/), Python 3.

```bash
# one-time setup, from the repository root
(cd web && npm install)
(cd radar && uv sync)
cp web/.env.example web/.env.local   # then set VITE_SKIP_LOGIN=true to skip Firebase sign-in

# run everything
./bin/closedsnow start dev
```

This starts the web app at <http://localhost:5173>, radar on port 8000, and a mock chat guide on port 8100. Ctrl-C stops them. Add `--no-radar` to run without radar.

Optional: to run it as plain `closedsnow` from any directory, link it onto your PATH once (run from the repo root, then open a new terminal):

```bash
mkdir -p ~/.local/bin
ln -s "$PWD/bin/closedsnow" ~/.local/bin/closedsnow
```

Without the launcher you can run just the frontend with `cd web && npm run dev`, but chat and radar calls need their backends running.

Other commands: `closedsnow check` (builds, tests, contract checks) and `closedsnow chat "<question>"`. See `bin/README.md` for all options and environment variables. To use the real guide instead of the mock, see `api/README.md`.

## Want more detail?

- `docs/architecture.md`: component map, ports, request flow
- `docs/chat-guide.md`: product brief for the guide
- Each component's own `README.md`
- `AGENTS.md`: rules for AI agents working in this repo
- `docs/adr/`: why each major decision was made
