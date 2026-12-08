# radar

FastAPI tile server for the Storm Watch map (`/map` in `web/`; design in `docs/storm-watch-design.md`, ADR-0034). It was `tropopoint/backend`.

## What it serves

`/healthz` and `/v1/*`: status, stations, alerts, convective outlooks, CAPE, snow squall, mesoscale discussions, composite reflectivity, GOES and single-site radar (including volume and cross-section). Every request, `/healthz` included, needs the header `x-radar-api-secret`.

Data comes from public sources only: NEXRAD Level II, MRMS and GOES from public S3 buckets, plus NWS and SPC over HTTP. There is no account system here.

## Run it

```bash
cd radar
uv sync
RADAR_API_SECRET=local-dev uv run uvicorn app.main:app --reload
```

Or run `closedsnow start dev` from the repository root, which starts it with the web app and the mock guide. Docs: `http://127.0.0.1:8000/docs`. Tests: `uv run pytest -q`.

## Environment

| Variable | Meaning |
| --- | --- |
| `RADAR_API_SECRET` | Required. At least 32 bytes in production. `local-dev` is accepted only when `K_SERVICE` is unset, so it works locally and in dev only. |
| `RADAR_ALLOWED_ORIGIN` | CORS origin, default `http://localhost:3000`. |
| `RADAR_LOCAL_CACHE` | Cache folder when no bucket is set, default `/tmp/radar-cache`. In production this is a volume. |
| `RADAR_CACHE_BUCKET` | Optional Google Cloud Storage cache bucket. Leave empty on the home server (ADR-0039). |
| `RADAR_RATE_PER_MINUTE` / `RADAR_RATE_BURST` | Per-client request budget (ADR-0054), default 1200 a minute with a burst of 400, keyed on Cloudflare's `CF-Connecting-IP`. `0` turns it off. Over it: 429 with `Retry-After`. |
| `NWS_USER_AGENT` | Contact string for NWS requests; NWS rejects requests without one. Copy `.env.example` to `.env` and set your own. |
| `TROPOPOINT_GOES_PREFETCH` | Set to `0` to turn off the GOES prefetch thread (used in dev and tests). The name is kept from the old project. |

## Deployment

Production runs in a container behind the gateway (`radar/Containerfile`, `deploy/`, ADR-0039). The old Vercel and Cloud Run runbook was removed.
