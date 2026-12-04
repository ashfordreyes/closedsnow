# NEXRAD Level II Radar

`frontend/` is the Vercel Next.js map. `backend/` is the FastAPI/xradar Cloud Run service.

The app runs local-only: there are no accounts or sign-in, and display preferences
persist in the browser's localStorage.

## Local development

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

Run these in two terminals. The backend uses `/tmp/radar-cache` instead of Cloud Storage. Both processes use the same development-only proxy secret.

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
python -m pip install -e .
RADAR_ALLOWED_ORIGIN=http://localhost:3000 RADAR_API_SECRET=local-dev uvicorn app.main:app --reload
```

```bash
cd frontend
npm install
RADAR_API_URL=http://localhost:8000 RADAR_API_SECRET=local-dev npm run dev
```

Open `http://localhost:3000`. The FastAPI docs are at `http://localhost:8000/docs`.

## Deployment

For a private, single-developer Google Cloud and Vercel setup, follow the copy/paste guide in [DEPLOYMENT.md](DEPLOYMENT.md). It uses a protected Vercel preview and a server-only proxy secret so the Cloud Run API cannot be called directly without authorization.
