# ClosedSnow Guide: product and design brief

Source: the user's final presentation for the "LLMs & You" course (2026-12-03, `ideas/ClosedSnow_Guide (2).pptx`) and `ideas/ideas.txt`. Written 2026-12-04. Chat front end: ADR-0032. Login: ADR-0026. Harness: ADR-0028. Notes store: ADR-0029. Design source of truth is still the Miro board (AGENTS.md section 4); if this file and the board disagree, ask the user.

Status: `api/` has a first slice (2026-12-06, ADR-0035): agent loop, MCP server with `get_conditions`, number check, turn log. `check_webcam` was added on 2026-12-07 (ADR-0041; reads `observations/latest.json`, schema v1 or v2). The other four tools are planned. "Built" below otherwise means built before this brief (forecast, webcam CNN, site).

## What it is

A chat guide that tells a skier where to ski today at Massanutten or Wintergreen (Virginia) and shows the proof. The user types what kind of day they want (groomers or bumps, park, how much ice they tolerate, which day). The agent checks tools first, then answers in a few sentences with the numbers it used and the webcam photo.

Pitch line from the deck: "On my home mountain, my own local knowledge beats every forecast app." Most skiers visit a few times a season and cannot build that knowledge. The guide supplies it.

Customer: skiers and riders who visit Massanutten or Wintergreen a few times a season.

## Why it exists (gaps in what is out there)

- Forecasts are for a grid box, not a trail.
- Snow reports are plain numbers and rarely say "skip that side today".
- Webcams exist but you need local knowledge to know which to check and what you are seeing.

Closest competitor: OpenSnow (paid, closed API, regional forecasters). The user uses and respects it. The differentiators are the conversation and the proof: a station-trained ML forecast, a webcam CNN that checks conditions on camera, local trail notes, and a free open API.

## Answer rules (hard requirements for agents)

1. Every number in an answer must trace to a tool result in the same turn. Code checks this; on failure one retry, then a safe fallback. Never let the model invent a figure.
2. Attach the webcam photo when a webcam was checked.
3. Say what was not checked (for example "Grooming: not checked").
4. Quote notes as "local notes say" and show trail and date. Old notes are flagged by date.
5. Keep answers to a few sentences.
6. Log tokens, cost and tool calls for every turn.

Example (illustrative, numbers invented): a user asks "Going Saturday, intermediate, want park then bumps, Massanutten or Wintergreen?" and the agent compares summit station temperatures, cites the summit cam and the park cam, and adds a local-notes tip (north-facing groomers hold up best, ski them before noon).

## Request flow

Skier on the chat page at `/` (React in `web/`, ADR-0032; Firebase sign-in, streaming, photos) -> Cloudflare -> gateway (Caddy, ADR-0039) -> agent harness in `api/` -> tools -> answer. The page calls `POST /api/v1/chat/completions` (OpenAI-style streaming) and sees the harness as one model called "closedsnow-guide". Until `api/` exists, `bin/mock_guide.py` answers on the same port (ADR-0033).

Harness loop:
1. System prompt sets the resort, the time, the rules and the tool list.
2. The model picks tools, usually one to three.
3. The harness runs them and returns typed results.
4. The model writes a short answer from those results.
5. Code checks every number against the results.
6. Tokens, cost and tool calls are logged.

## The six tools (MCP, typed to match `contracts/` schemas)

| Tool | Returns |
|---|---|
| `get_conditions(resort)` | Latest station reading at base and summit: temperature, humidity, wind, and how old the reading is |
| `get_forecast(resort, hours)` | LightGBM forecast from station history and NOAA HRRR, with its recent accuracy |
| `check_webcam(resort, cam)` | Webcam CNN result as a line of text the agent can quote, plus a link to the image |
| `get_cloud_map(resort)` | Live cloud overlay, about every 5 minutes. Coarse but shows where cloud is |
| `get_true_color(resort)` | Daily satellite true-color map of the mountain |
| `search_notes(resort, question)` | Local notes on which trails hold snow, which ice up, and when |

Webcam output format is still being designed. Example from the deck: `Summit cam, 9:40 AM: full snow cover (confidence 0.93). Grooming: not checked. Image: wg-summit-0940.jpg`. The change this semester: the CNN returns quotable text, not only a label.

## Stack (from the deck)

- Frontend: custom React chat page in `web/` (ADR-0032), TypeScript, Tailwind, Vite. Chat history stays in the browser (`localStorage`).
- API and harness: FastAPI, OpenAI-style endpoint, Pydantic AI loop, MCP tool server, number check.
- Models: Claude or OpenAI API (switched by config), LightGBM forecasts, TF/Keras webcam CNN (ADR-0038).
- Data: WeatherSTEM stations and cams, NOAA HRRR, cloud and true-color overlays, Parquet + DuckDB for mountain notes, SQLite logs.

Built already: forecast data and model work, webcam CNN, site. Built, with a mock guide behind it: the chat page. Planned: the chat guide pieces (harness, MCP tools, notes search).

## Satellite true-color: switch from MODIS to VIIRS

MODIS Terra stopped new observations on 2026-12-01 (NASA Earthdata MODIS-to-VIIRS transition notices, Nov 2026). Plan: use VIIRS true color from NASA GIBS (375 m, daily). Do not build on MODIS Terra layers.

## Mountain notes (RAG)

A Parquet table of the user's own notes per mountain. Columns: `resort` (massanutten or wintergreen), `trail_area`, `note` (one or two sentences in the user's words), `tags` (holds_snow, icy, sun, wind, crowds), `written` (date, so old notes can be flagged), plus an embedding vector column in the same file. Example: "Ices up by early afternoon once the sun has been on it. Ski it first thing."

Retrieval: DuckDB filters by resort and matching tags, embedding similarity ranks the rest, top three come back with trail and date. A few hundred notes fit in one file, so there is no vector database (ADR-0029).

## Ideas not committed (from `ideas/ideas.txt`)

Treat as purple (idea to explore). Do not build without the user's go-ahead.

1. **Response ratings.** Built 2026-12-08 (ADR-0049): about 1 in 5 answers asks "How was this answer?" with Bad / Fine / Good, at most once per conversation; only the score and turn id are stored.
2. **User video and photo uploads with a social side.** The CNN's visual confirmation is a main selling point, so host users' GoPro videos and photos. Terms would say uploads may be used as a training dataset in return for free hosting. This gives a free dataset. Needs terms of service, moderation, storage cost and consent design before any work. **Shelved 2026-12-08 by the user: moderation is the blocker.**
3. **User-submitted notes.** Users contribute notes that are added to the Parquet notes table, making it easier to expand to other mountains. Needs a review step so unreviewed text never reaches the model as "local notes". **2026-12-08: the user wants this next, as user condition submissions written to a staging area, never straight to Parquet; design not decided yet.**

Note: `vision/README.md` ("Not built yet") holds a separate deferred list for the vision project (candidate training, reservoir monitoring, equipment control). Idea 2 above overlaps with its rule that only human-reviewed labels may train a model, so uploaded videos must not become training labels without review.

## Open questions

- Exact webcam CNN text format.
- Which embedding model to use for notes.
- Whether the number check covers units and rounding or exact string matches only.
