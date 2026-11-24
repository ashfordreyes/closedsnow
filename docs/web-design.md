# Website design (web/ and the public side of api/)

Status as of 2026-11-24. Decisions marked **decided** come from the user (ADR-0012, ADR-0013). Items marked **proposed** are open until the user approves them.

## Positioning

A snowmaking forecast, not a snowfall forecast. The headline question on every resort page is "Can they make snow tonight, and for how many hours?", answered from the wet-bulb model in `forecast/` (ADR-0011).

## Decided

| Item | Decision |
|---|---|
| Payment | Pure pay-what-you-want support. Paying unlocks nothing. Everything is free for everyone |
| API access | Needs an API key, also for $0 users |
| Resorts | Massanutten only at launch. Resort pages come from one reusable template |
| Visual style | U.S. Web Design System (USWDS) |
| Payment frequencies | One-time, monthly and yearly |
| Slider amounts | $0, or $3 to $20 |
| API key delivery | Emailed to the address given (verifies it). Provider not chosen yet |
| Free rate limit | 10 requests per day per key for now. Revisit when the API is built |
| Frontend stack | React, TypeScript, Tailwind CSS, Vite (ADR-0013) |
| PayPal | Only if Stripe offers it as a payment method for the account |

## Pages

| URL | Page | Content |
|---|---|---|
| `/` | Home | Redirects to, or embeds, the one launch resort. Short product strip at the bottom |
| `/resorts/<slug>/` | Resort forecast (template) | Snowmaking window headline, hourly wet-bulb chart with the threshold band, base vs summit (inversions), current station readings, last-updated time |
| `/accuracy/` | How it works / Accuracy | Method in plain English, scores vs HRRR and persistence from the 2026-27 forward test, known failure cases |
| `/api/` | API docs | Quickstart, get a key, auth, endpoints, `curl` and Python examples, rate limits, changelog. Reference generated from the API's OpenAPI spec |
| `/support/` | Support | Pay-what-you-want slider |
| `/about/` | About | Who, why, "free as possible", roadmap |

## Resort template

- One page template, one data record per resort. Adding a resort means adding a record and a trained model, not new page code.
- The record (slug, name, lat/lon, base and summit elevations, snowmaking threshold, station id, timezone) has one source of truth. **Proposed:** it lives with the forecast config and is served by the API at `/v1/resorts`; the site reads it at build time, so the site never holds its own copy.
- The URL already includes the slug (`/resorts/massanutten/`), so a second resort needs no URL change.

## USWDS usage

- Use: Public Sans and USWDS design tokens, header and footer, side navigation (API docs), alerts (stale data, outages), summary box (the snowmaking window headline), cards, tables, and the range slider (`usa-range`) for the support page.
- **Do not use** the "An official website of the United States government" banner, the federal identifier footer, or NWS/NOAA logos. USWDS code is public domain, but those identity components are for federal sites only. A USWDS weather page can be mistaken for weather.gov, so the footer states "Not affiliated with the National Weather Service or Massanutten Resort."

## Support page flow

1. Slider (`usa-range`) from $0 upward, with a one-time / recurring toggle.
2. At $0: no checkout. Show a thank-you message.
3. Above $0: `api/` creates a Stripe Checkout Session with the chosen amount (`price_data.unit_amount`; `recurring` added for the recurring option) and redirects to Stripe's hosted page. Card data never reaches our servers. No per-price Stripe products.
4. Because paying unlocks nothing, no webhook or supporter database is needed. Stripe's dashboard is the record. Recurring supporters cancel through Stripe's hosted customer portal.
5. Wording is "support" or "pay what you want", never "donation" (not a nonprofit).

## API keys

- A key is tied to an email, so it can be rate-limited, revoked, and its owner contacted about breaking changes.
- No user accounts or passwords. Only an email and a key, stored hashed.
- The key gates the API, not the data. The website's own forecast data is public (baked into the static pages), so the key exists for rate limits and contact, not secrecy.

## Stack

- `web/` (decided, ADR-0013): React + TypeScript + Tailwind CSS, built with Vite as a static single-page app with React Router. USWDS is applied as a *style*: its design tokens (colors, Public Sans, spacing, type scale) live in the Tailwind theme, and the few components the site needs are small React components that follow USWDS markup and accessibility patterns. The USWDS CSS package itself is not loaded, so there is one styling system, not two.
- Data: the site reads static JSON files (`/data/resorts.json`, `/data/<slug>/forecast.json`). Until the model is live these are labelled sample files in `web/public/data/`; stage 7 writes the real ones in the same shape, and the shape is then pinned in `contracts/`.
- `api/` (proposed): FastAPI, SQLite for API keys, Stripe Checkout, a transactional email provider (not chosen).
- Charts: hand-written SVG in React (one line chart), no chart library.

## Implementation (web/)

- Run: `cd web && npm install && npm run dev`. Check: `npm run build` (type-check and build) and `npm test` (Vitest).
- Resort template: `web/src/pages/ResortPage.tsx`, reading `/data/resorts.json` and `/data/<slug>/forecast.json`. Shapes in `web/src/data/types.ts`. Sample files are synthetic and flagged `"sample": true`, which shows a warning on the page.
- Snowmaking windows: `web/src/lib/snowmaking.ts`. An hour counts when wet-bulb is at or below the resort threshold at both base and summit.
- Endpoints the pages already call, for `api/` to implement:
  - `POST /v1/support/checkout` with `{ "amountUsd": 3..20, "frequency": "one_time" | "monthly" | "yearly" }` returns `{ "url": "<Stripe Checkout URL>" }`. The API must re-check the amount and frequency.
  - `POST /v1/keys` with `{ "email": "..." }` emails a key and returns 2xx.
- Until `api/` exists these calls fail and the pages say the feature isn't live yet.
- Static hosting must serve `index.html` for unknown paths (single-page app routing).

## Open questions

1. Email provider for API keys (for example Postmark, Resend or Amazon SES).
2. Hosting for `web/` (static) and `api/`.
3. Snowmaking wet-bulb threshold for Massanutten (sample data assumes 28 °F, see `docs/plan.md`).
4. Snowmaking rule: does a window need both base and summit at or below the threshold (current rule), or is the summit alone enough for partial snowmaking?
5. Domain name. The API docs use `closedsnow.example` as a placeholder.
