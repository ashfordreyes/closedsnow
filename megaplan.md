# Megaplan: chat-first ClosedSnow frontend with a "Storm Watch" map

Hand this whole file to a coding agent as its prompt. Written 2026-12-04 from a planning session with the user. Every decision marked **Decided** was made by the user in that session. Do not reopen these decisions. If something in the repo contradicts them, stop and ask.

---

## 0. Before you write any code

1. Read `AGENTS.md` and follow it. The rules are mandatory:
   - Add a `changelog.txt` line for every file you change, in the same turn.
   - Add the ADRs listed in section 9.
   - Update the Miro board as described in section 9.
   - Do not commit or push unless the user asks.
   - Claude Code and Codex log conversations through hooks. Do not log by hand.
2. Read these files:
   - `docs/chat-guide.md`: the product brief, the answer rules and the tool list.
   - ADR-0021, 0022, 0023, 0026 and 0028 in `docs/adr/`.
   - `tropopoint/DESIGN.md`: the map design rules you will carry over.
3. Read the Miro board (https://miro.com/app/board/uXjVEKyAdio=/, see `docs/miro-board.md`). It already partly describes this work, but it differs from the user's latest decisions. Section 9 lists the differences. The user's decisions in this file win.
4. `git status` shows uncommitted work in `new-web/src/main.tsx` and `new-web/.env.example`. It adds a dev-only `VITE_SKIP_LOGIN` flag. Build on top of it. Do not revert it.

## 1. Goal

Turn `new-web/` from a marketing page plus a login page into a **chat-first app**:

- **Chat is the main feature (Decided).** It is the ClosedSnow Guide: a skier asks where to ski today at Massanutten or Wintergreen and gets a short answer with the numbers and the webcam photo behind it. Chat opens at `/`.
- **"Storm Watch" (Decided name)** is the tropopoint plan-view radar map with its overlays. It is ported into `new-web/`, restyled and rebranded. A clearly visible button in the chat header opens it at `/map`.
- The current marketing home page moves to `/about`.
- `api/`, the real agent harness, **does not exist yet**. The chat is built against the planned OpenAI-style streaming contract (section 4). A **standalone mock guide server** stands in for the harness on the port the real `api/` will use later.
- **A local CLI, `bin/closedsnow` (Decided).** It starts the whole app, talks to the guide from the terminal, and runs every test, including a check that the guide follows the contract. It is modelled on `tropopoint/bin/tropopoint` (section 5.8).

## 2. Decisions already made (do not reopen)

| Topic | Decision |
|---|---|
| Chat UI | A custom React chat page in `new-web/`. **Open WebUI is dropped** (this supersedes ADR-0023). |
| Chat backend this pass | Frontend only, plus a standalone dev-only mock guide server that speaks the streaming contract. Do not create `api/`. |
| Local tooling | A `bin/closedsnow` CLI with the commands `start dev|prod`, `chat` and `check`. It is Python, like the tropopoint launcher, and you run it from bash. |
| Map scope | Plan-view map, overlays, legends, station picker and settings. **No 3D volume, no cross-section.** |
| Map design | A full page at `/map`. Restyled in Tailwind with tropopoint's dark, map-first tokens. **The USWDS and SCSS dependencies are dropped.** It is rebranded "Storm Watch". |
| Landing | Chat at `/`, the marketing home at `/about`, login at `/login`, the map at `/map`. |
| Auth | **Signing in is required for chat**, through Firebase (ADR-0026). Each request carries the Firebase ID token. **The map is public.** |
| Chat history | Kept in `localStorage`, with a sidebar list of conversations and a "New chat" button. Nothing is stored on a server. |
| Map name | "Storm Watch". The page title is "Storm Watch · ClosedSnow". |

## 3. What exists today (verified 2026-12-04)

- **`new-web/`**: Vite 8, React 19, TypeScript 7 and Tailwind v4.
  - Theme tokens are in `src/index.css`: `ink`, `glacier`, `glacier-dark` and `frost`.
  - `src/main.tsx` is a pathname switch: `/login` goes to `Login`, everything else to `Home`. `Login` is lazy-loaded. `VITE_SKIP_LOGIN` (dev only) shows `Home` on `/login`.
  - `src/firebase.ts` initialises Firebase Auth from the `VITE_FIREBASE_*` variables.
  - `src/Login.tsx` handles email/password, Google popup, password reset and sign-out. After sign-in, its "Continue" link goes to `/`.
  - `src/Home.tsx` is the marketing page. The product name appears only there.
  - There is no router, no test runner and no `public/` folder.
- **`old-web-exists-for-docs/src/radar/`**: an earlier **Vite port** of the tropopoint plan-view map (ADR-0021).
  - It is almost identical to `tropopoint/frontend`: `RadarMap.tsx` differs by 6 lines, `api.ts` by 14 and `Masthead.tsx` by 16.
  - It already solves the Vite-specific problems:
    - MapLibre worker: `maplibregl.setWorkerUrl(workerUrl)` with `maplibre-gl/dist/maplibre-gl-worker.mjs?url`.
    - `VITE_RADAR_API` instead of `NEXT_PUBLIC_*`.
    - `<a>` instead of `next/link`.
    - A Vite dev and preview proxy that sends `/v1` to the radar backend with the `x-radar-api-secret` header (see `old-web-exists-for-docs/vite.config.ts`).
  - **Start the port from here.** Use `tropopoint/frontend/` as the reference for current behaviour.
- **`tropopoint/backend/`**: a FastAPI service.
  - Every request needs `x-radar-api-secret`. Locally the value is `local-dev`. Deployed, the secret must be 32 bytes or more.
  - Endpoints include:
    - `/v1/status` and `/v1/stations`
    - `/v1/radars/{station}/latest` and its tiles
    - `/v1/composite/*` (MRMS)
    - `/v1/goes/{sector}/*`
    - `/v1/alerts`
    - `/v1/outlooks/day1`, `/v1/cape/*`, `/v1/snowsquall/*` and `/v1/mesoscale-discussions/latest`
  - To run it:
    ```
    cd tropopoint/backend && python -m venv .venv && . .venv/bin/activate && pip install -e . && RADAR_API_SECRET=local-dev uvicorn app.main:app
    ```
    It listens on `127.0.0.1:8000`.
- **`tropopoint/DESIGN.md`**: the map design system: dark only, a "no text directly on map imagery" rule, contrast floors, one decorative accent, and a low-power mode. The tokens live in `tropopoint/frontend/app/globals.css` (1,111 lines, USWDS-based).
- **`api/` and `contracts/` do not exist.**

## 4. The chat contract (frontend and mock both follow it; `api/` implements it later)

Use the OpenAI Chat Completions streaming shape, which is what ADR-0023 and ADR-0028 planned for the harness. Do not invent fields.

- **Request**: `POST /api/v1/chat/completions`
  - Headers: `Authorization: Bearer <Firebase ID token>`, `Content-Type: application/json`, `Accept: text/event-stream`.
  - Body: `{ "model": "closedsnow-guide", "stream": true, "messages": [{ "role": "user" | "assistant", "content": string }] }`.
  - The frontend sends the conversation's messages, capped at the most recent 20. It never sends a system prompt: the harness owns the system prompt, the resort, the time and the rules.
- **Response**: Server-Sent Events. Each event is `data: <json>`, and the text arrives in `choices[0].delta.content`. The stream ends with `data: [DONE]`.
- **Errors** are a non-200 status with a JSON body `{ "error": { "message": string } }`:
  - 401 means the token is missing or invalid.
  - 429 means rate limited.
  - 5xx means a server failure.
- The answer is **Markdown**. A webcam photo arrives as a Markdown image `![Summit cam, 9:40 AM](url)` (answer rule 2 in `chat-guide.md`). The frontend shows the text as it receives it. It **never edits, rounds or reformats numbers**: the harness's number check (answer rule 1) only means something if the frontend shows exactly what it was sent.
- `/api` is the chat namespace and `/v1` stays the radar namespace, so the two proxies never collide.
- Put the TypeScript types for this contract in one module, `src/chat/contract.ts`, so `api/` can be checked against it later. Do not create `contracts/` JSON Schemas yet. That happens when `api/` is built.

## 5. Work to do

### 5.1 App shell and routing

- Keep the plain pathname switch in `main.tsx`; do not add a router dependency. The routes are `/` (Chat), `/about` (Home), `/login` (Login) and `/map` (Storm Watch).
- Lazy-load every page with `lazy()`, so MapLibre (about 1 MB) is only loaded on `/map` and Firebase is only loaded on the pages that need it.
- Every unknown path shows Chat. Hosting falls back to `index.html`, as it does today.
- Navigation uses plain `<a href>` links. Chat state lives in `localStorage`, so a full page load between chat and map loses nothing.
- Move the header and footer in `Home.tsx` so they make sense at `/about`:
  - The header links to "Chat" (`/`), "Storm Watch" (`/map`) and Log in.
  - The hero button "See Massanutten" becomes "Ask the guide", linking to `/`.
  - Leave the copy otherwise unchanged. The user writes the product copy.
- Update `<title>` per page. One line in each page component is enough.

### 5.2 Auth for chat

- Add a small hook, `src/auth.ts` → `useUser()`. It returns `undefined` while loading, `null` when signed out, and the user when signed in. `Login.tsx` reuses it instead of its own `onAuthStateChanged`.
- When signed out, `/` shows a short signed-out state inside the chat layout: a heading, one line of text, and "Log in" and "Create free account" buttons linking to `/login?next=/` and `/login?signup&next=/`. Do not redirect automatically: the page should still say what the product is.
- `Login.tsx`: after sign-in, go to `next` **only if it is a same-origin path starting with `/` and not `//`**. Otherwise go to `/`. This prevents an open redirect.
- Get the token with `user.getIdToken()` on **every request**. The Firebase SDK refreshes it when needed. Never store the token in `localStorage`.
- On a 401, show "Your session expired. Log in again." with a link, and keep the user's typed text.
- **Dev bypass**: when `import.meta.env.DEV && VITE_SKIP_LOGIN === "true"`:
  - `useUser()` returns a fake dev user (`uid: "dev"`, `email: "dev@localhost"`) **without importing Firebase**, so the app runs with no Firebase config.
  - Requests send no `Authorization` header.
  - The mock guide accepts that only when it was started with `--allow-anonymous`. The CLI passes that flag when the skip flag is on (section 5.8).
  - Update the comment in `.env.example` to say what the flag now does. The current behaviour of showing Home on `/login` is no longer needed.

### 5.3 Chat page (`/`)

Layout: a ChatGPT-style app, in the existing light ClosedSnow theme (`ink`, `glacier`, `frost`).

- **Header**:
  - The "ClosedSnow" wordmark, linking to `/about`.
  - A **"Storm Watch" button** linking to `/map`. It is a primary or outline button, always visible on mobile as well, with a small radar icon (inline SVG).
  - An account menu with the user's email and "Sign out".
- **Sidebar**:
  - "New chat", then the list of conversations, newest first. Each title is the first user message cut to about 40 characters. Each one can be deleted, with a confirmation.
  - On narrow screens the sidebar collapses behind a menu button.
- **Empty state**: one line saying what the guide does, plus 3 or 4 suggested prompts as buttons. For example:
  - "Massanutten or Wintergreen this Saturday? Intermediate, want groomers."
  - "Is it cold enough to make snow at Massanutten tonight?"
  - "Which trails hold up best on a sunny afternoon?"
- **Messages**:
  - User messages appear on the right. Assistant messages appear on the left and render as Markdown.
  - While text streams in, show a typing indicator, a "Stop" button that aborts the request, and auto-scroll that stops when the user scrolls up.
- **Composer**:
  - An auto-growing textarea. Enter sends, Shift+Enter adds a new line. The input is disabled while a reply streams.
  - Limit it to 2,000 characters and show a counter near the limit.
- **Errors**: show them inline on the failed assistant message, with a "Retry" button. Offline and 5xx errors get a friendly message. Never show a stack trace or raw HTML.
- **Markdown rendering is a trust boundary**, because model output is untrusted:
  - Use `react-markdown` with `remark-gfm` for tables and lists, and **no raw HTML**. Do not add `rehype-raw`.
  - Links open in a new tab with `rel="noopener noreferrer"`. Allow only `http:` and `https:` URLs.
  - Images: allow only `https:` and same-origin URLs. Show them at most 100% of the message width. Clicking one opens the full-size image in a new tab. Each image has `alt` text taken from the Markdown.
- **Footer note** under the composer, in small text: "Answers cite live station, forecast and webcam data. Check conditions before you go." The user may reword it.
- **Accessibility**:
  - The message list is `role="log"` with `aria-live="polite"`. Announce the full message once streaming finishes, not every token.
  - Every control is reachable by keyboard and has a visible focus ring. Focus returns to the composer after sending.

### 5.4 Chat logic (pure modules; these are the parts to test)

- `src/chat/stream.ts`: `streamChat(messages, token, signal)` is an async generator that `POST`s the request, parses the SSE stream with `fetch` and `ReadableStream` (no SSE library), and yields text deltas.
  - It must handle `data:` lines split across network chunks, blank keep-alive lines, `[DONE]`, and an error JSON in the stream or in the HTTP status.
  - It throws a typed error, `ChatError` with `{ status, message }`.
- `src/chat/storage.ts`: conversations in `localStorage`.
  - **The key is scoped to the user**: `closedsnow:chats:v1:<uid>`, so two people on one computer do not see each other's chats.
  - The shape is `{ id, title, createdAt, updatedAt, messages: [{ role, content, error? }] }[]`.
  - Keep at most 50 conversations, dropping the oldest.
  - If the write fails because storage is full, drop the oldest conversation and retry once. If it still fails, keep the conversation in memory and show a one-time notice.
  - Ignore unparseable stored data. Do not crash, and do not delete it silently: keep it under a `.corrupt` key.
- `src/chat/useChat.ts`: a React hook that connects the two modules. It sends, appends deltas to the last assistant message, and handles stop, retry, new chat, select and delete. It saves after each finished or failed reply, not on every token.

### 5.5 Mock guide server (stands in for `api/`)

- Write `bin/mock_guide.py`, a **standalone server that uses only the Python standard library** (`http.server` with `ThreadingHTTPServer`). It must run on the system `python3` with no venv and no installs.
- It binds to `127.0.0.1` only, default port **8100**: the port the real `api/` will use. The frontend never knows whether it is talking to the mock or the real harness. That is the point: when `api/` exists, it replaces the mock on the same port and nothing else changes.
- `new-web/vite.config.ts` proxies `/api` to `CHAT_BACKEND` (default `http://127.0.0.1:8100`) for both `server` and `preview`, next to the `/v1` radar proxy. The mock never ships in a build, because it is not part of `new-web`. Document `CHAT_BACKEND` in `.env.example`.
- Command-line flags: `--port`, `--allow-anonymous`, and `--fast`, which streams with no delays and is used by `closedsnow check`.
- It handles `POST /api/v1/chat/completions`:
  - With no `Authorization: Bearer` header, it returns 401 with the section 4 error JSON, unless it was started with `--allow-anonymous`.
  - It does not verify Firebase tokens: it cannot, and it is dev-only. Any non-empty Bearer value is accepted.
  - It streams a canned answer, about 20 to 40 ms per word (none with `--fast`), in the exact SSE shape from section 4.
  - It handles a client that disconnects mid-stream (`BrokenPipeError` or `ConnectionResetError`) quietly, without a traceback.
- `GET /healthz` returns `{"status":"ok","mock":true}`, so the CLI can wait until the server is ready and report that it is the mock.
- The canned answers follow the answer rules in `docs/chat-guide.md`:
  - A few sentences.
  - It says what was not checked.
  - It quotes local notes as "local notes say", with trail and date.
  - It includes one webcam image.
  - **Every answer starts with "(Mock answer, made-up numbers.)"** so it is never mistaken for real data.
- Pick the answer from keywords in the prompt (Massanutten, Wintergreen, snowmaking, otherwise a default). Include one answer with a Markdown table.
- The webcam image is a placeholder SVG served by the mock at `/api/mock/webcam.svg`. Draw a simple mountain and the text "Mock webcam". **Never use a real resort's webcam image.** The Markdown image uses that same-origin path, so it loads through the Vite proxy.
- Test inputs:
  - A prompt containing `!error` returns 500.
  - `!midstream` sends a few deltas, then an error event inside the stream.
  - `!slow` streams slowly, for testing Stop.
  - `!401` returns 401.
- The frontend sends no special header for the dev bypass. With the bypass on, it simply sends no `Authorization` header (section 5.2).

### 5.6 Storm Watch map (`/map`)

**Port**:
- Copy `old-web-exists-for-docs/src/radar/{components,lib}` into `new-web/src/map/`.
- Bring over the 6/14/16 lines of differences from `tropopoint/frontend`: diff each file and take tropopoint's version unless the line is a Vite adaptation.
- Leave out `RadarVolume3D`, `RadarCrossSection`, `volume-fill`, `AltitudeReference`, the 3D and cross-section links in the masthead, and the data-notes, privacy and terms page links.

**Restyle**:
- Remove `@uswds/uswds`, `sass` and `globals.css`/`uswds.scss` from the map. Do not add them to `new-web/package.json`.
- Turn the `usa-*` markup (about 45 uses) into Tailwind classes.
- Define the dark palette from `tropopoint/DESIGN.md` §2 as **Tailwind theme tokens** in `src/index.css`, under a `storm-` prefix, for example:
  - `--color-storm-canvas: #1b1b1b`
  - `--color-storm-panel: #2d2e2f`
  - `--color-storm-raised: #3d4551`
  - `--color-storm-border-control: #8d9297`
  - `--color-storm-text: #edeff0`
  - `--color-storm-text-secondary: #c6cace`
  - `--color-storm-text-muted: #a9aeb1`
  - `--color-storm-primary: #58b4ff`
  - `--color-storm-accent: #ffbe2e`
  - `--color-storm-critical: #f39268`
  - `--color-storm-positive: #70e17b`
  - `--color-storm-info: #00bde3`
- The map page uses only these tokens. Chat keeps the light tokens.
- **Keep the DESIGN.md rules**:
  - No text directly on map imagery. Everything over the map sits on a scrim (`rgba(45,46,47,.92)` + `backdrop-blur`).
  - Control outlines at least 3:1 contrast.
  - `--text-muted` only on the panel surface.
  - Primary blue is the only decorative hue. Gold, red, green and cyan carry state only.
  - Low-power mode removes blur, shadows and animations through `html[data-low-power]`. Keep its global override.
- Keep a small `src/map/map.css` only for what Tailwind cannot reach: MapLibre's own control and popup classes, and the low-power override. Import `maplibre-gl/dist/maplibre-gl.css` in the map page only.

**Rebrand**:
- Remove every user-visible "Tropopoint" string. The masthead reads **"Storm Watch"**, with a **"← Back to chat"** link to `/` and the ClosedSnow wordmark.
- Rename the `localStorage` keys from `tropopoint:*` to `closedsnow:storm-watch:*`, and drop the `firndb:` legacy fallback in `storage.ts` (this is a new app, so there is nothing to migrate).
- Remove `window.__TROPOPOINT_API__`, which was for the desktop shell.

**Keep the data credits**:
- The attribution strip stays and must still credit Esri, NASA GIBS, NOAA/NWS, NOAA MRMS, SPC and GOES. This is a licence requirement, not decoration.

**Winter framing (layer set unchanged)**:
- Every overlay from the plan view is kept, as Decided.
- When there is no station in the URL or saved preferences, start centred on the Virginia resorts:
  - Massanutten is about 38.40 N, 78.75 W **[verify]**.
  - Wintergreen is about 37.93 N, 78.94 W **[verify]**.
  - Use zoom 7, with the nearest NEXRAD station from `/v1/stations` selected. Compute the nearest one; do not hard-code it.
- Add two small fixed markers for the resorts, with labels on a scrim per the no-text-on-imagery rule.
- List "Snow squall parameter" and "MRMS composite" first in the overlay list. The default overlays stay the same as tropopoint's.

**MODIS → VIIRS**:
- MODIS Terra stopped new observations on 2026-12-01 (see `docs/chat-guide.md`), so the "MODIS Terra true color" basemap will soon show nothing new.
- Switch it to NASA GIBS **VIIRS** corrected-reflectance true colour. Likely layer ids are `VIIRS_NOAA20_CorrectedReflectance_TrueColor` or `VIIRS_SNPP_CorrectedReflectance_TrueColor` with the `GoogleMapsCompatible_Level9` tile matrix.
- **Check the layer id, tile matrix and date availability against the GIBS WMTS capabilities document before using them.**
- Update the label to "VIIRS true color", and update `modisDate()` (rename it), its comment and the data-age entry.
- Make the same change in `tropopoint/frontend/lib/basemaps.ts` and its `RadarMap.tsx` label, because ADR-0021 says the fork gets fixes in both places.

**Wiring**:
- Register the MapLibre worker in the map entry (see `old-web-exists-for-docs/src/radar/main.tsx`).
- Add the `/v1` radar proxy with the `x-radar-api-secret` header to `new-web/vite.config.ts`, for both `server` and `preview`. Use `RADAR_BACKEND` (default `http://127.0.0.1:8000`) and `RADAR_API_SECRET` (default `local-dev`).
- **The secret stays server-side in the Vite config. Never put it in a `VITE_*` variable.**
- `VITE_RADAR_API` stays optional and defaults to the page's own origin. Document all three in `.env.example`.

**Backend down**:
- If `/v1/status` or `/v1/stations` fails, show an in-panel error: "Storm Watch data is unavailable right now. Retry". The basemap still renders. Never leave a blank screen.

**Dependencies**:
- Add `maplibre-gl` and `@types/geojson`.
- Do not add `three` or `@react-three/*`.

### 5.7 Tests

- Add `vitest` as a dev dependency and an `npm test` script.
- Test the pure modules only:
  - `stream.ts`: lines split across chunks, `[DONE]`, keep-alives, an error status, error JSON in the stream, and an abort.
  - `storage.ts`: the per-user key, the 50-conversation cap, the quota fallback, and corrupt data.
  - The `next` redirect check: accepts `/`, `/map`; rejects `//evil.com`, `https://evil.com`, `javascript:...`.
  - The nearest-station helper.
- No component snapshot tests.
- The mock guide and the CLI are covered by `closedsnow check` (section 5.8), not by Vitest.

### 5.8 The `closedsnow` CLI (`bin/closedsnow`)

**Model it on `tropopoint/bin/tropopoint`.** Read that file first. It is a Python script with no extension, run as a command, and its process handling is battle-tested:
- process groups;
- SIGTERM with a 5 s grace period, then SIGKILL;
- SIGINT, SIGTERM and SIGHUP handlers, so no server is orphaned;
- the alternate screen and cursor restore;
- `.env` merging (built-in defaults < the component's `.env` file < the shell).

Reuse its approach. Copy `Service`, `parse_dotenv`, `build_env` and the signal handling into the new file, and generalise `render` from two columns to N columns. **Do not import from or edit `tropopoint/bin/tropopoint`**: tropopoint is a vendored snapshot (ADR-0022). Use the standard library only.

Install it the same way as the tropopoint launcher: `ln -s "$PWD/bin/closedsnow" ~/.local/bin/closedsnow`. Put this in the usage text and in `new-web`'s docs.

**Commands** (`closedsnow --help` prints this list; an unknown command exits with code 2 and prints the usage):

1. **`closedsnow start dev|prod`**: starts the whole app in a split-screen monitor, one column per service, like `tropopoint start`. Ctrl-C stops everything.
   - **radar**: `tropopoint/backend/.venv/bin/uvicorn app.main:app` on `127.0.0.1:8000`, with `RADAR_API_SECRET=local-dev` and `--reload` in dev mode.
   - **guide**: `python3 bin/mock_guide.py --port 8100`. If `VITE_SKIP_LOGIN=true` (in `new-web/.env.local` or the shell), it adds `--allow-anonymous`.
     - If `CHAT_BACKEND` is set, it does **not** start the mock. The column shows "external: <url>" and its `/healthz` result. That is how you point the app at a real `api/` you run yourself.
     - Do not guess how `api/` will start. Starting `api/` automatically is a follow-up for whoever builds it.
   - **web**: `npm run dev` in `new-web/` (port 5173). In prod mode it runs `npm run build` first, then `npm run preview` (port 4173).
     - It passes `RADAR_BACKEND`, `RADAR_API_SECRET` and `CHAT_BACKEND` through, so the Vite proxies reach the other two services.
   - **Header**: each column header shows the service's URL: the web URL, the radar `/docs`, and the guide `/healthz`.
   - **Preflight**, before starting anything:
     - Check that `tropopoint/backend/.venv` and `new-web/node_modules` exist. If one is missing, print the exact setup commands and exit 1, as the tropopoint launcher does.
     - Check that ports 8000, 8100 and 5173 (or 4173) are free. If a port is in use, say which one and by what if you can find out, then exit 1. Do not kill anything.
   - **Missing radar backend**: if the backend venv is missing but the user only wants chat, `--no-radar` skips it. `/map` then shows its "unavailable" state, which also exercises that path.

2. **`closedsnow chat "<message>"`**: sends one user message to the guide and **streams the reply to the terminal** as it arrives. This is how you test the harness by hand.
   - The target is `CHAT_BACKEND`, defaulting to `http://127.0.0.1:8100`. It posts straight to the guide, not through Vite.
   - `--token <id-token>`, or the `CLOSEDSNOW_TOKEN` environment variable, sets the Bearer token. With neither, it sends no Authorization header. Never print the token or write it to a file.
   - `--raw` prints the raw SSE lines instead of the joined text, for debugging the contract.
   - `--history <file.json>` sends earlier messages, using the `messages` shape from section 4.
   - When it finishes, print a dim summary line: HTTP status, time to first token, total time, and the number of deltas. On an error, print the error message and exit 1.
   - If nothing is listening, print "Guide not running at <url>. Start it with: closedsnow start dev" and exit 1.

3. **`closedsnow check`**: runs every check for the whole app, prints a PASS, FAIL or SKIP table, and exits 1 if anything failed. SKIP never fails the run, but each SKIP line says why.
   - **new-web**: `npm run build`, then `npm test`.
   - **radar backend**: `tropopoint/backend/.venv/bin/python -m pytest -q`. SKIP if the venv or pytest is missing, and print the install command.
   - **radar smoke**:
     - Start uvicorn on a free port with `RADAR_API_SECRET=local-dev` and `TROPOPOINT_GOES_PREFETCH=0`, so there is no network prefetch.
     - Wait for `/healthz` to answer.
     - Check that `/healthz` with the secret returns 200, and that a request without the secret returns 401.
     - Stop it.
   - **guide contract**: the test of the harness. Start `bin/mock_guide.py --fast` on a free port, or use `CHAT_BACKEND` if it is set, which tests the real `api/` with the same checks. Then check:
     - A normal message returns 200 with `Content-Type: text/event-stream`. Every `data:` line except `[DONE]` is JSON with `choices[0].delta.content` as a string. The stream ends with `data: [DONE]`. The joined text is not empty.
     - With no Authorization header, it returns 401 and the body matches `{"error":{"message":<string>}}`. Skip this check only if the target is the mock started with `--allow-anonymous`.
     - `!401` returns 401, `!error` returns 500, and `!midstream` puts an error inside the stream. Each has the error JSON shape. These are mock-only test inputs, so skip them when `CHAT_BACKEND` points at the real `api/`.
     - Bad request bodies (not JSON, or `messages` missing or empty) return 4xx with the error JSON, never 500.
     - For mock only: the answer starts with "(Mock answer, made-up numbers.)" and contains a Markdown image whose URL loads with 200 and `image/svg+xml`.
   - **api/**: if `api/` exists and has a test suite, run it. Otherwise SKIP with "api/ not built yet".
   - **Cleanup**: always stop every server the check started, even after a failure or Ctrl-C. Use `try/finally` and the same process-group shutdown as `start`.

**Shared rules for all commands**:
- Find the repo root from the script's own path, so the CLI works from any directory, as tropopoint's does.
- Never print secrets. `RADAR_API_SECRET=local-dev` is a known dev value and may be shown. Any other value is shown as `[set]`.
- Colours only when stdout is a TTY.

**README**: write a short `bin/README.md` covering install (the symlink), the three commands, the environment variables (`CHAT_BACKEND`, `RADAR_BACKEND`, `RADAR_API_SECRET`, `VITE_SKIP_LOGIN`, `CLOSEDSNOW_TOKEN`), the default ports, and how to point the app at a real `api/` later.

## 6. Non-goals (do not build)

- `api/`, the Pydantic AI harness, MCP tools, the number check, SQLite logs, or `contracts/` schemas.
- Open WebUI in any form.
- The 3D volume, the cross-section, and tropopoint's data-notes, privacy and terms pages.
- Server-side chat history, including the Firestore idea on the Miro board (it stays a purple idea), chat search, or sharing.
- Response ratings, user uploads or user-submitted notes (the ideas in `docs/chat-guide.md`).
- The deployed radar proxy (ADR-0022 says a deployed page needs a server-side proxy holding the secret), and Cloudflare deployment. Write it down as a follow-up instead.
- Retiring `tropopoint/frontend` or deleting `old-web-exists-for-docs/`.
- New marketing copy, pricing or resort pages.

## 7. Acceptance checks (run them and report the real output)

1. `cd new-web && npm install && npm run build` passes with no TypeScript errors. In the build output, MapLibre is in a separate chunk that the `/` entry does not load.
2. `npm test` passes.
3. `VITE_SKIP_LOGIN=true closedsnow start dev --no-radar`, with no Firebase config:
   - `/` shows the chat.
   - A suggested prompt streams a mock answer that starts with the mock label, with the placeholder webcam image.
   - Stop works (use `!slow`), Retry works (use `!error`), and `!401` shows the session-expired message.
   - Reloading keeps the conversation. New chat and delete work.
4. With the bypass off and Firebase configured (only if the user has set up `.env.local`; otherwise say it was skipped):
   - Signed out, `/` shows the signed-out state.
   - Logging in returns to `/`.
   - Requests carry `Authorization: Bearer`.
5. Run `closedsnow start dev` (set up `tropopoint/backend/.venv` first; it did not exist on 2026-12-04) and open `/map`:
   - The map centres on the Virginia resorts and radar tiles load.
   - Overlays toggle, the legends show, Settings opens (units and low power), and the VIIRS layer loads tiles.
   - "Back to chat" works.
   - With the backend stopped, `/map` shows the unavailable message and the basemap.
6. `grep -ri tropopoint new-web/src` finds nothing visible to users. Comments that credit the source are fine.
7. Keyboard only: you can send a message, open the Storm Watch page, and toggle an overlay. Focus is always visible.
8. If a browser tool is available, take screenshots of `/`, `/map` and `/about` at desktop and mobile widths. Check them yourself before reporting.
9. CLI:
   - `closedsnow check` exits 0. Paste its table into the report.
   - With the guide running, `closedsnow chat "Is it cold enough to make snow at Massanutten tonight?"` streams the mock answer and prints the summary line.
   - `closedsnow chat --raw "hi"` shows SSE lines that end in `[DONE]`.
   - `closedsnow chat "hi"` with nothing running prints the "Guide not running" hint and exits 1.
   - Ctrl-C in `closedsnow start dev` leaves no process on ports 8000, 8100 or 5173. Check with `ss -ltnp`.
   - Break one check on purpose, for example stop the mock from sending `[DONE]`. `closedsnow check` must then exit 1 and name the failing check. Undo the break afterwards.

## 8. Order of work

1. Shell, routing and auth hook, including the `/about` move and the dev bypass.
2. The contract types, `stream.ts`, `storage.ts`, and their tests.
3. `bin/mock_guide.py`, the `/api` Vite proxy, and `bin/closedsnow` with the `chat` and `check` commands. The guide contract checks prove the mock before any UI depends on it.
4. `closedsnow start`.
5. The chat UI, tried through `closedsnow start dev`.
6. The map: port, restyle and rebrand. Add the radar columns to `start` and `check` as it lands.
7. VIIRS, in both copies.
8. The acceptance checks.
9. ADRs, changelog, Miro board and docs (section 9).

After step 5, stop and give the user a short report with what to try in the browser and the terminal. Continue with the map if they say so. If you are running non-interactively, continue.

## 9. Records to update (AGENTS.md)

**ADRs** (the next free number is 0031; check `docs/adr/` first):
- **ADR-0031: Custom React chat in new-web replaces Open WebUI.**
  - Cover: the chat at `/`, sign-in required, `localStorage` history scoped to the user, the OpenAI-style SSE contract at `/api/v1/chat/completions`, and the dev-only mock.
  - Trade-off: we write streaming, Markdown safety and history ourselves.
  - Set ADR-0023's Status to `superseded by ADR-0031`.
  - The Miro board already names "ADR-0031 (replaces ADR-0023)", but the file does not exist yet. This ADR creates it.
- **ADR-0032: "Storm Watch" map in new-web, restyled in Tailwind, no USWDS.**
  - Cover: plan view only, the `storm-` tokens that carry over DESIGN.md's rules, the `/map` route, the `/v1` dev proxy, MODIS → VIIRS, and that the code is still a fork of `tropopoint/frontend`.
  - Set ADR-0021's Status to `superseded by ADR-0032`.
- If you put the routing change in its own ADR (a pathname switch with lazy pages, replacing ADR-0026's "until there are more pages" note), number it 0033. Otherwise cover it in ADR-0031.
- **The next free number: `closedsnow` CLI and standalone mock guide.**
  - Cover: the mock is a separate stdlib server on `api/`'s port instead of a Vite plugin, so that `api/` can replace it without changing anything else, and `closedsnow check`'s contract test can run against both the mock and the real harness.
  - The CLI copies tropopoint's launcher patterns instead of importing them, because tropopoint is a vendored snapshot.
  - Alternatives: a Vite dev plugin mock (it cannot be tested from outside the browser, and it would have been thrown away when `api/` arrived); a bash script (signal handling and the split-screen view are fragile in bash, and the tropopoint launcher is already Python).

**changelog.txt**: one line per logical change, with the time from `date -u +"%Y-%m-%d %H:%M:%SZ"`.

**Docs**:
- `docs/chat-guide.md`: the request flow and stack lines still say Open WebUI. Change them to the React chat (ADR-0031).
- `docs/miro-board.md`: update it if the layout changes.

**Miro board** (it differs from these decisions today):
- The chat box says "Chat page in new-web/ (React, /chat): one conversation, no sidebar". Change it to: chat at `/`, sidebar history in localStorage, dev mock until `api/`.
- Remove or update the box that says "Open WebUI … trusts that header" (login section). It is obsolete.
- In the radar section, show "Storm Watch" in `new-web/` at `/map`, linked from the chat. Add a connector from the chat box to it.
- Add a "Mock guide (bin/mock_guide.py, port 8100)" box next to the `api/` box, with a dashed connector labelled "stands in for". Add a grey tool pill reading "closedsnow CLI".
- The `web/` box says "/radar/ map page". Mark that it moved to `new-web/`.
- **Never recolour existing tags.** Colours on new tags are guesses: say so in your report.
- Add a blue status sticky with the date.
- Check that every ADR number on the board exists in `docs/adr/`.

## 10. Report at the end

Write the report in short, plain language:

- What works.
- The real output of each acceptance check.
- What you skipped and why, for example the Firebase check if there was no `.env.local`.
- The Miro tag colours you guessed.
- Follow-ups:
  - The deployed radar proxy.
  - The real `api/` implementing section 4.
  - Possible Firestore history.
  - Retiring `tropopoint/frontend` once the fork has settled.
