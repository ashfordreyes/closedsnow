# NEXRAD Level II Radar

Tropopoint is a desktop app (Tauri). `frontend/` is the Next.js map, exported as static files;
`backend/` is the FastAPI/xradar service, frozen into a sidecar the app starts on a private
loopback port. There are no accounts, no hosted service and no sign-in; display preferences
persist in the webview's localStorage. To build an installer, see [DESKTOP.md](DESKTOP.md).

## Development in a browser

### Quick start

Link the launcher once, from the repository root:

```bash
ln -s "$PWD/bin/tropopoint" ~/.local/bin/tropopoint
```

Then, from anywhere:

```bash
tropopoint start dev

# optimized build, no reload — much faster on older hardware
tropopoint start prod
```

This starts both servers with the environment described below and draws a split monitor —
backend on the left, frontend on the right — so you can watch both log streams at once.
Ctrl-C stops both. It expects the setup below to have been done already, and prints the
commands you still need if it has not.

Values you have set in `backend/.env`, `frontend/.env.local`, or your shell take
precedence over the development defaults.

### Manual

Run these in two terminals. The backend caches under the system temp directory.

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
python -m pip install -e .
RADAR_ALLOWED_ORIGIN=http://localhost:3000 uvicorn app.main:app --reload
```

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`. The page calls the backend directly at `http://127.0.0.1:8000`.
The FastAPI docs are at `http://127.0.0.1:8000/docs`.
