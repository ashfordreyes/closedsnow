# ClosedSnow CLI

From the repository root, put the launcher on your PATH.

```bash
mkdir -p ~/.local/bin
ln -s "$PWD/bin/closedsnow" ~/.local/bin/closedsnow
```

Install the web dependencies with `cd web && npm install`. Each Python component has its own uv environment (ADR-0037). To set up Storm Watch and the checks, run the following from the repository root.

```bash
(cd radar && uv sync)
(cd api && uv sync --extra test)
(cd vision && uv sync --extra dev)
```

- `closedsnow start dev` runs the web dev server on port 5173, radar on port 8000, and the mock guide on port 8100. Ctrl-C stops the services it started. `start prod` builds the web app and runs its preview on port 4173. Use `--no-radar` to run chat without the radar environment.
- `closedsnow chat "Is it cold enough to make snow at Massanutten tonight?"` streams a response directly from the guide. Add `--raw` to see the SSE lines or `--history file.json` to send earlier messages as a JSON array of `role` and `content` objects. Use `--token` or `CLOSEDSNOW_TOKEN` when the guide requires a Firebase ID token.
- `closedsnow check` runs the web build and tests, the radar tests and smoke check, the guide contract checks, the `api/`, `vision/` (base and `ml`) and `forecast/` tests, and a validity check of every `contracts/*.schema.json`. The table gives a reason for each skip.

The launcher reads `web/.env` and `web/.env.local`, with the shell taking precedence. Radar also reads `radar/.env`.

| Variable | Purpose |
| --- | --- |
| `CHAT_BACKEND` | Guide origin. Unset to use the mock at `http://127.0.0.1:8100`. Set it to an independently running guide to point both the Vite proxy and CLI at it. |
| `RADAR_BACKEND` | Vite radar proxy origin, default `http://127.0.0.1:8000`. |
| `RADAR_API_SECRET` | Server-side radar proxy secret, default `local-dev`. |
| `VITE_SKIP_LOGIN` | Set to `true` for a fake chat account in Vite dev mode. `closedsnow start dev` sets it for you (overriding `.env.local`) unless `CHAT_BACKEND` points at an external guide; the mock guide then permits anonymous requests. |
| `CLOSEDSNOW_TOKEN` | Bearer token for terminal chat or checking an external guide. |

When the real `api/` is available, start it separately and set `CHAT_BACKEND` to its origin. With `CLOSEDSNOW_TOKEN` supplied, `closedsnow check` runs the guide contract against that server.
