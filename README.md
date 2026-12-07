# ClosedSnow

Component map: `docs/architecture.md`. Rules for agents: `AGENTS.md`.

## Run the web app locally

Prerequisites: Node.js with npm, [uv](https://docs.astral.sh/uv/), Python 3.

```bash
# one-time setup, from the repository root
(cd web && npm install)
(cd radar && uv sync)
cp web/.env.example web/.env.local   # then set VITE_SKIP_LOGIN=true to skip Firebase sign-in

# run everything
./bin/closedsnow start dev
```

Optional: to run it as plain `closedsnow` from any directory, link it onto your PATH once (run from the repo root, then open a new terminal):

```bash
mkdir -p ~/.local/bin
ln -s "$PWD/bin/closedsnow" ~/.local/bin/closedsnow
```

`./bin/closedsnow start dev` starts the web app at <http://localhost:5173>, radar on port 8000, and a mock chat guide on port 8100. Ctrl-C stops them. Add `--no-radar` to run without radar.

Without the launcher you can run just the frontend with `cd web && npm run dev`, but chat and radar calls need their backends running.

Other commands: `closedsnow check` (builds, tests, contract checks) and `closedsnow chat "<question>"`. See `bin/README.md` for all options and environment variables.
