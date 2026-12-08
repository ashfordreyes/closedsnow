# Self-hosting ClosedSnow on the home PC (ADR-0039)

Everything runs on one machine in rootless Podman containers managed by systemd (Quadlet files). Cloudflare Tunnel connects the internet to it. No inbound ports are opened. **This folder only holds files. Nothing here has been run or installed for you**, and the containers have not been built yet (the session that wrote them had no Podman).

```
browser -> Cloudflare -> cloudflared (outbound) -> gateway (Caddy) -> web files | /api/* guide | /v1/* radar
vision timer -> observations/latest.json -> guide (read-only)
```

| Unit | What | Notes |
| --- | --- | --- |
| `closedsnow-gateway` | Caddy: built web app, `/api/*` to the guide, `/v1/*` to radar (adds the radar secret) | published on `127.0.0.1:8080` only |
| `closedsnow-guide` | `api/` harness, Firebase sign-in required | pod network only |
| `closedsnow-radar` | `radar/` tile server | pod network only, cache on a volume |
| `closedsnow-tunnel` | `cloudflared` | outbound only |
| `closedsnow-vision-capture.timer` | every 15 min: capture, then `observe` | **off until you enable it** |
| `closedsnow-backup.timer` | nightly backup to R2 | **off until you add R2 credentials** |

## Requirements

- A systemd Linux with **Podman 5.0 or newer** (Quadlet needs 4.4; `Secret=…,type=env` needs 4.5; the files were written for 5.x but **not yet checked against Fedora 44's exact Podman version**: run `podman --version` and `/usr/lib/systemd/system-generators/podman-system-generator --user --dryrun` to catch syntax problems).
- `git`, `sqlite3` and `rclone` (backups only). Python 3 for `bin/closedsnow`.
- **Server OS.** Not decided yet; the plan works on any systemd distro. Staying on Fedora is the easy path: Podman and Quadlet are first-class, and `dnf-automatic` gives security updates (use Fedora Server, or turn on `dnf-automatic` with `apply_updates = yes` on the current install; Fedora releases are supported for about 13 months, so plan a yearly upgrade). On Debian or Ubuntu Server: install `podman` from the release you choose (check it is 4.4+; Debian 13 and Ubuntu 24.04+ qualify), use `unattended-upgrades` instead of `dnf-automatic`, use `ufw` instead of `firewalld`, and skip SELinux (the `:Z` volume suffix is harmless there).

## Install

1. Create a dedicated user and let its services run without a login:
   ```bash
   sudo useradd --create-home closedsnow
   sudo loginctl enable-linger closedsnow
   sudo mkdir -p /srv/closedsnow/{vision,datasets} && sudo chown -R closedsnow: /srv/closedsnow
   ```
   Mount the 1 TB HDD at `/srv/closedsnow` (an `/etc/fstab` entry). Everything big lives there; the guide reads `datasets/` and `vision/observations/` read-only.
2. As that user, clone the repo to `~/closedsnow`, copy `datasets/` into `/srv/closedsnow/datasets`, and create the config folder:
   ```bash
   mkdir -p ~/.config/closedsnow
   cp ~/closedsnow/vision/config/registry.v1.json ~/.config/closedsnow/
   cat > ~/.config/closedsnow/deploy.env <<'ENV'
   FIREBASE_PROJECT_ID=your-firebase-project-id
   NWS_USER_AGENT=ClosedSnow (contact: you@your-domain)
   RADAR_ALLOWED_ORIGIN=https://closedsnow.your-domain
   ENV
   ```
   Put the public `VITE_FIREBASE_*` values (not secrets) in `web/.env.local`; `closedsnow deploy` passes them to the web build.
3. Create the **Podman secrets**. Each command reads the value from the prompt, so it never lands in shell history or a file in the repo:
   ```bash
   head -c 48 /dev/urandom | base64 | tr -d '\n' | podman secret create radar-api-secret -
   read -rs -p "Anthropic key: " K; printf %s "$K" | podman secret create guide-anthropic-key -; unset K
   read -rs -p "Tunnel token: " T; printf %s "$T" | podman secret create cloudflare-tunnel-token -; unset T
   ```
   The radar secret must be at least 32 bytes; this makes 64 characters.
4. Create the Cloudflare Tunnel (once): Cloudflare dashboard, Zero Trust, Networks, Tunnels, create a tunnel, copy its token into the secret above, and add a public hostname (your domain) with service `http://closedsnow-gateway:8080`. Add the same domain to Firebase's authorized domains.
5. Deploy: `cd ~/closedsnow && closedsnow deploy --dry-run`, read the plan, then `closedsnow deploy`.
6. Vision, later: confirm the webcam URL and the resort's terms, set `capture.snapshot_url` in `~/.config/closedsnow/registry.v1.json`, then `systemctl --user enable --now closedsnow-vision-capture.timer`.

## Updating

```bash
cd ~/closedsnow && git pull && closedsnow deploy
```

`deploy` rebuilds only the images whose folders changed since the last deploy (`--all` forces everything), installs the Quadlets, restarts what changed, waits for health checks and prints a table. It never runs `git pull` itself.

## Security checklist

- [ ] No inbound ports. Firewall closed except SSH from the LAN, key-only (`PasswordAuthentication no`). The gateway listens on `127.0.0.1` only; Cloudflare reaches it through the tunnel.
- [ ] Automatic security updates on (`dnf-automatic` or `unattended-upgrades`), and a reboot window for kernel updates.
- [ ] Rootless containers under a dedicated user with no sudo. Each container: non-root user, read-only root filesystem, `NoNewPrivileges`, all capabilities dropped, only the volumes it needs.
- [ ] Secrets only as Podman secrets (`podman secret ls` shows names, never values). Never in the repo, an image, or a log. The scan in `.githooks` and CI guards the repo.
- [ ] Cloudflare: a rate-limiting rule on `/api/*` (each request costs LLM money), "Always use HTTPS", HSTS on, and optionally Cloudflare Access in front while testing. The services limit themselves too (ADR-0054, below); the Cloudflare rule stops floods before they reach your PC.
- [ ] A **spend cap** on the Anthropic API key (in the Anthropic console), above the guide's own daily budget (`GUIDE_DAILY_BUDGET_USD`, default $5).
- [ ] Firebase: only your domain under Authentication, Authorized domains; the guide runs with `FIREBASE_PROJECT_ID` and never `GUIDE_ALLOW_ANONYMOUS`.
- [ ] Keep the radar secret out of the browser: only the gateway adds `x-radar-api-secret`, and it overwrites any value a client sends.

If a container is compromised, the attacker gets:

| Container | Gets | Does not get |
| --- | --- | --- |
| gateway | the radar secret (its environment) and the public web files; can reach guide and radar | the LLM key, the tunnel token, any data volume |
| guide | the LLM key (spend-capped), the guide log, read-only station data and observations | the radar secret, the tunnel token, write access to data |
| radar | its own cache and the radar secret | the LLM key, tunnel token, any other data |
| tunnel | the tunnel token (can impersonate your hostname until rotated) | everything else |
| vision (timer) | the data volume, read-write | no secrets; the observe step has no network |

None of them can reach the host's files beyond their mounts, run as root, or load kernel modules.

## Limits (ADR-0054)

| Layer | Limits | Change with |
| --- | --- | --- |
| Guide | 6 chats/min and 150/day per user; $5 and 1000 turns per UTC day in total; 4 turns at once; 90 s per turn; 20 messages, 128 KB per request | `GUIDE_*` in `deploy.env` (list in `api/README.md`) |
| Radar | 1200 requests/min per client IP, burst 400 | `RADAR_RATE_PER_MINUTE`, `RADAR_RATE_BURST` in `deploy.env` (0 turns it off) |
| Gateway | 256 KB bodies, 10 s headers, 30 s body, 2 min idle, 120 s to the guide's first byte, 60 s to radar's | `deploy/gateway/Caddyfile` |
| Containers | memory guide 1 GB, radar 3 GB, gateway and tunnel 256 MB, vision 1 GB / 4 GB; 256 processes each; uvicorn concurrency guide 32, radar 200 | `PodmanArgs=` in each Quadlet, `CMD` in the Containerfiles |

The memory caps are first guesses: watch `podman stats` during first use and raise any container that is OOM-killed (`journalctl --user -u closedsnow-<name>` shows it).

## Efficiency

- Radar tile rendering is the CPU-heavy part. On the 8-core, 16 GB host, expect a few simultaneous map users to be fine; GOES prefetch and tile rendering are the spikes. Memory stays well below 16 GB with the cache on disk. Watch `podman stats` during the first real use before trusting this estimate.
- Static site: Cloudflare caches `/assets/*` (hashed names, immutable); `index.html` is `no-cache`. Add a Cache Rule for `/assets/*` if Cloudflare does not cache it by default.
- Radar tiles could also be cached at the edge, with short TTLs matching radar cadence. That is a follow-up (needs care so the secret and per-user data never enter a shared cache).
- The RTX 2060 is unused by the server (inference runs on CPU in the timer job), so it stays free for your own work.

## Backups (R2)

What cannot be re-created: the guide's SQLite log, `vision/labels/`, `vision/models/`, `vision/datasets/`, `vision/metadata.sqlite3`, and the mountain notes once they exist. Raw images are large and can be captured again going forward; **decide whether you want them backed up** (the script does not include `raw/`).

`deploy/backup/closedsnow-backup.sh` and `deploy/systemd/closedsnow-backup.{service,timer}` do the nightly copy with `rclone`. They stay **disabled** until you create an R2 bucket and token, run `rclone config` (remote name `closedsnow-r2`), write `~/.config/closedsnow/backup.env` with `CLOSEDSNOW_BACKUP_BUCKET=<bucket>`, and then `systemctl --user enable --now closedsnow-backup.timer`. The service file assumes the repo is at `~/closedsnow`.

## Troubleshooting

- `systemctl --user status closedsnow-radar`, `journalctl --user -u closedsnow-gateway -f`.
- `podman healthcheck run closedsnow-radar`. The radar health check sends the secret from the container's own environment, because radar demands it even on `/healthz`.
- Quadlet syntax errors show as missing units after `daemon-reload`; run the generator dry run above to see why.
