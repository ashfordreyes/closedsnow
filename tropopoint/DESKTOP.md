# Building the desktop app

Tropopoint is a Tauri desktop app. The installer contains three things:

- **The window**: a Tauri webview showing the static export of `frontend/` (`next build`
  with `output: "export"`, written to `frontend/out/`).
- **The backend**: `backend/` frozen with PyInstaller into one executable
  (`tropopoint-api`), shipped as a Tauri *sidecar*.
- **The shell**: `frontend/src-tauri/src/main.rs`. At launch it picks a free loopback
  port, starts the sidecar with that port and the OS per-user cache directory, waits for
  `GET /healthz`, and only then opens the window with `window.__TROPOPOINT_API__` set to
  `http://127.0.0.1:<port>` (read by `frontend/lib/api.ts`).

There is no hosted service, no proxy and no sign-in.

## Security model

- The backend binds `127.0.0.1` only and rejects any other `Host` header (DNS-rebinding
  defence); CORS allows only the webview origins (`tauri://localhost`,
  `http(s)://tauri.localhost`) and `http://localhost:3000` for `next dev`.
- Any other program on the same computer can still call the backend while the app runs.
  It serves public weather data and nothing private.
- The webview's Content Security Policy is `app.security.csp` in
  `frontend/src-tauri/tauri.conf.json` (static exports cannot send headers). The webview
  is granted `core:default` only; the sidecar is started from Rust, not from page script.
- When the shell exits (even by crash) the backend notices its stdin closing and quits.

## Prerequisites

| Tool | Notes |
| --- | --- |
| Rust (stable) via [rustup](https://rustup.rs) | `rustc -vV` is also how the sidecar script learns the target triple |
| Node.js | for the frontend and the Tauri CLI (`npm install` in `frontend/`) |
| Python 3.11+ | for the backend and PyInstaller |
| Linux only | `webkit2gtk-4.1`, `libappindicator`, `librsvg2`, `patchelf` dev packages — see the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/) |
| Windows only | WebView2 (preinstalled on Windows 11) and the MSVC build tools |

PyInstaller does not cross-compile: build each installer on its own operating system.

## Build an installer

```bash
cd backend
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install ".[build]"

cd ../frontend
npm install
npm run build:sidecar           # -> src-tauri/binaries/tropopoint-api-<triple>
npm run desktop:build           # -> src-tauri/target/release/bundle/
```

## Develop

Backend from source, window from `next dev`:

```bash
# terminal 1
cd backend && . .venv/bin/activate && TROPOPOINT_PORT=8000 python desktop_entry.py

# terminal 2 (the sidecar file must exist for the Tauri build to start; an empty
# placeholder named tropopoint-api-<triple> is enough when using TROPOPOINT_DEV_PORT)
cd frontend && TROPOPOINT_DEV_PORT=8000 npm run desktop:dev
```

Browser only (no Tauri/Rust): `bin/tropopoint start dev` runs the backend and `next dev`;
open `http://localhost:3000`. `lib/api.ts` falls back to `http://127.0.0.1:8000`.

## Not done yet

- **Code signing and notarization.** Unsigned builds trigger Windows SmartScreen and macOS
  Gatekeeper warnings. See Tauri's signing guides before distributing.
- **Auto-update** (`tauri-plugin-updater`) and a **release workflow** (e.g. `tauri-action`
  across a Windows/macOS/Linux matrix).
- **App icon.** `src-tauri/icons/` is generated from a placeholder; replace it with
  `npx tauri icon <1024px.png>`.
