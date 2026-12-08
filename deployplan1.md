# Deploy plan 1: what is left to put ClosedSnow on the internet

Written 2026-12-08. Sources: `deploy/README.md` (the runbook), ADR-0019, ADR-0026, ADR-0039, ADR-0054, `miniplan.md` section B, `docs/architecture.md`.

## Where things stand

**Done (in the repo, merged to `main`):**
- Quadlet files, the Caddy gateway, the `closedsnow deploy` command, the backup script and the runbook (`deploy/`).
- Request limits at four layers (ADR-0054): guide, radar, gateway, containers.
- Firebase token check in the guide, closed by default (ADR-0035). Chat, ratings, webcam images and map actions work against the mock guide.
- CI per component and a secret scan.

**Not done: everything that touches your accounts or your PC.** Nothing has been installed, built or started on the host. `deploy/README.md` says so itself. The Containerfiles and Quadlets were written before Podman was available, so they have never been built or run.

Your PC now has Podman 5.8.9 (`podman --version`). The README's check against the Quadlet generator has still not been done.

## What you have to handle, in order

### 1. Decisions only you can make

| Decision | Why it blocks | Suggested default |
| --- | --- | --- |
| **Domain name** | Cloudflare hostname, Firebase authorized domain and `RADAR_ALLOWED_ORIGIN` all need it | Buy one through Cloudflare Registrar so DNS is already there |
| **Server OS** | The plan works on any systemd Linux; ADR-0039 left it open | Stay on Fedora (Quadlet and `dnf-automatic` are first-class). Fedora needs a yearly upgrade |
| **Back up raw webcam images?** | The backup script skips `raw/` (large) | Skip them; labels, models and the guide log are what cannot be recreated |
| **Webcam terms** | Capturing frames from a resort's camera may need permission | Read the resort's terms before enabling capture (step 8) |

### 2. Accounts to create (nobody has done these)

1. **Cloudflare**: account, domain, then Zero Trust, Networks, Tunnels, create a tunnel. Copy the token. Add a public hostname for your domain with service `http://closedsnow-gateway:8080`.
2. **Firebase / Google Cloud**: a project with Authentication on (email/password and Google). Under Authorized domains, add only your domain. You need the project id and the public web config values (`VITE_FIREBASE_*`).
3. **Anthropic API key**, with a **spend cap in the console above the guide's own budget** (`GUIDE_DAILY_BUDGET_USD`, default $5). The cap is the backstop if the guide's own accounting misses something.
4. **Cloudflare R2** bucket and token, only if you want the nightly backup (step 9).

### 3. Prepare the host

1. Check Podman and the Quadlet syntax:
   ```bash
   podman --version
   /usr/lib/systemd/system-generators/podman-system-generator --user --dryrun
   ```
2. Install `git`, `sqlite3`, `rclone` (backups only).
3. Create the `closedsnow` user, enable linger, mount the 1 TB HDD at `/srv/closedsnow`, create `vision/` and `datasets/` under it (README Install step 1).
4. Security basics: firewall closed except key-only SSH from the LAN, automatic security updates, a reboot window.

### 4. Configure

1. As the `closedsnow` user: clone the repo to `~/closedsnow`, copy `datasets/` to `/srv/closedsnow/datasets`.
2. Copy `vision/config/registry.v1.json` to `~/.config/closedsnow/`.
3. Write `~/.config/closedsnow/deploy.env` with at least `FIREBASE_PROJECT_ID`, `NWS_USER_AGENT` (must contain a real contact), `RADAR_ALLOWED_ORIGIN=https://<your-domain>`. Limits can be tuned here too (`GUIDE_*`, `RADAR_RATE_*`).
4. Put the public `VITE_FIREBASE_*` values in `web/.env.local` on the host (the file exists on this dev machine; it is not copied for you).
5. Create the three Podman secrets (`radar-api-secret`, `guide-anthropic-key`, `cloudflare-tunnel-token`) with the prompt commands in the README.

### 5. First deploy

```bash
cd ~/closedsnow
closedsnow deploy --dry-run   # read the plan
closedsnow deploy
```

**Expect the first run to hit problems.** No Containerfile or Quadlet has been built or run. Likely trouble spots: image build errors, SELinux volume labels, file permissions on read-only mounts, health checks, and the guide's mount of the observations folder. Fix them one at a time with `journalctl --user -u closedsnow-<name>`. Any fix that changes a decision gets an ADR.

### 6. Check it works

- Open `https://<your-domain>`: the map loads with radar tiles, and `/healthz` through the tunnel is fine.
- Sign up, sign in, ask the guide a question. Confirm an unsigned request to `/api/v1/chat/completions` gets a 401.
- Confirm radar tiles are refused without the secret header when reached directly, and that the browser never sees the secret.
- Watch `podman stats` under real use. The container memory caps (guide 1 GB, radar 3 GB, others 256 MB, vision 1 GB / 4 GB) are guesses; raise any container that is OOM-killed.

### 7. Cloudflare settings after it is live

- "Always use HTTPS" and HSTS on.
- One **rate-limiting rule on `/api/*`** (the free plan allows one). The services limit themselves, but this stops floods before they reach your PC.
- A Cache Rule for `/assets/*` if Cloudflare does not cache it by default. Do not cache `index.html`.
- Optional while testing: Cloudflare Access in front of the whole site.

### 8. Vision pipeline (can wait until after the site is live)

The site works without it. The guide's webcam tool simply has no data until this is running.

1. Confirm each camera URL still works and the resort allows it, then set `capture.snapshot_url` in `~/.config/closedsnow/registry.v1.json`. Check the 4 ROIs against a real frame.
2. `systemctl --user enable --now closedsnow-vision-capture.timer`.
3. Label frames over several days, `build-dataset`, run the Colab notebook, evaluate, publish, promote a model.

Note: `deploy/README.md` says the capture timer runs every 15 minutes, but `deploy/systemd/closedsnow-vision-capture.timer` ticks every 5 minutes (each camera is still fetched at a random 10 to 20 minute gap, ADR-0043). The README line is out of date.

### 9. Backups (optional but recommended before real users)

Create the R2 bucket and token, run `rclone config` (remote name `closedsnow-r2`), write `~/.config/closedsnow/backup.env` with `CLOSEDSNOW_BACKUP_BUCKET=<bucket>`, then `systemctl --user enable --now closedsnow-backup.timer`. Do a test restore once.

## Known gaps that are not blockers

- Per-user rate windows reset when the guide restarts. The daily budget does not (it is read from the turn log).
- Timed-out turns are not counted toward the daily budget, so the Anthropic console cap matters.
- Images are built on the host. Building in CI and `podman auto-update` is a follow-up.
- Radar tiles are not cached at the edge (follow-up).
- Uptime depends on home power and internet. Fine for now; ADR-0019 says to revisit once there are paying users.
- Mountain notes (RAG) and several guide tools are still planned, not built (`docs/chat-guide.md`).
- No sign-up abuse protection beyond the limits (anyone can make a Firebase account). Consider email verification before launch.

## Suggested order

1. Decide domain and OS, create Cloudflare, Firebase, Anthropic accounts (set the spend cap now).
2. Prepare the host, run the Quadlet dry run.
3. Configure, create secrets, `closedsnow deploy --dry-run`, then `closedsnow deploy`. Fix first-run problems.
4. Verify, then apply the Cloudflare settings.
5. Backups.
6. Vision, whenever you are ready.
