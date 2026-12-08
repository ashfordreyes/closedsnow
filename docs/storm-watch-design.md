# Tropopoint Design System

Source of truth for all visual and UI decisions in this repository. Read this before
changing markup, CSS, or anything that affects how the product looks. Every token below
exists as a CSS custom property in `frontend/app/globals.css`; use the token, never the
literal value.

## Settings

The masthead Settings gear (an icon button, `aria-label="Settings"`) opens the native settings dialog. The dialog uses the modal
z-layer, panel spacing/radius tokens, a segmented Metric/Imperial button group for Units,
and a Low-power rendering checkbox.

**Low power mode** (`tropopoint:low-power` in localStorage, mirrored to `<html data-low-power>`)
is an escape hatch for weak GPUs: it makes `--bg-scrim` near-opaque, removes
`backdrop-filter`, shadows, transitions and animations, and lowers map/3D render quality
(1x pixel ratio, no antialiasing, no tile fade). Any new blur or shadow is covered by the
global override in `globals.css`; do not add blur that bypasses it.

---

## 1. Principles

Tropopoint is a **map-first instrument**, not a document. The radar imagery is the
content; every piece of chrome is a thin, quiet layer floating over it.

- **USWDS, dark, unbranded, professional.** Components are U.S. Web Design System
  (`usa-*`) markup and classes, themed dark from USWDS system colors. The site name is
  plain text; there is no logo, tagline or credit line.
- **Federal-identity prohibition.** Tropopoint is not a federal site. Never use
  `usa-banner`, `usa-identifier`, the flag, or ".gov"/"official website" trust copy.
- **Performance budget.** `frontend/app/uswds.scss` forwards only the packages the app
  renders, uses the USWDS "system" font stack (no webfonts) and no USWDS JavaScript; React
  components own behavior and adopt the `usa-*` markup.
- **Technical language, no explanatory copy.** A control's type and visible state carry
  its meaning: checkbox tiles for independent overlays, a select for exclusive choices,
  verb buttons ("Load latest scan", "Retry").
- **USWDS overrides live in `globals.css`.** USWDS ships light-theme component colors on
  inner elements (e.g. the alert's fill and text on `.usa-alert__body`), so an override
  must target the element USWDS paints, not its parent. Check the compiled rule before
  overriding it.

Aesthetic in three words: **calm, precise, legible.**

---

## 2. Color palette

The product is dark-only. A radar sweep is a luminous signal; a dark ground keeps the
color ramp readable and prevents the UI from competing with the data. Every value is a
USWDS system color (named beside it in `globals.css`).

### Basemap

The default ("standard") basemap is **Esri World Dark Gray Canvas** with its reference
labels, built inline by `defaultBaseStyle()` in `frontend/lib/basemaps.ts`;
`NEXT_PUBLIC_MAP_STYLE` may replace it. The chrome is designed against a dark ground: a
light default basemap makes panels read as floating boxes and drops any text drawn over the
map below contrast.

### Surfaces

| Token | USWDS | Hex | Use |
| --- | --- | --- | --- |
| `--bg-canvas` | gray-90 | `#1b1b1b` | Page ground, behind the map; 3D scene background |
| `--bg-panel` | gray-cool-80 | `#2d2e2f` | Overlay panels; opaque base under alert tints |
| `--bg-panel-raised` | gray-cool-70 | `#3d4551` | Accordion buttons, hover rows |
| `--bg-inset` | gray-90 | `#1b1b1b` | Inputs, selects, tiles, wells |
| `--bg-scrim` | gray-cool-80 @ 92% | `rgba(45,46,47,.92)` | Backing for anything over the map |

Panels use `--bg-scrim` plus `backdrop-filter: blur(12px)`. **No text is ever drawn
directly on map imagery**: anything over the map (panels, the attribution strip, the footer
links, floating buttons) sits on `--bg-scrim`, because imagery can be any brightness.

### Borders

| Token | USWDS | Hex | Use |
| --- | --- | --- | --- |
| `--border-subtle` | gray-cool-70 | `#3d4551` | Dividers inside a panel |
| `--border-default` | gray-cool-60 | `#565c65` | Panel outlines (decorative) |
| `--border-control` | gray-cool-40 | `#8d9297` | Outlines of inputs, selects, tiles, outline buttons, range track |
| `--border-strong` | gray-cool-30 | `#a9aeb1` | Control hover, selected outlines |

A control's outline is its boundary, so it must clear 3:1 against both the panel and its
own fill (`--border-control` is 4.3:1 on panel, 5.5:1 on inset); never outline a control
with `--border-default` (2.0:1). Borders are 1px; never use a border for emphasis.

### Text

| Token | USWDS | Hex | Use | On `--bg-panel` |
| --- | --- | --- | --- | --- |
| `--text-primary` | gray-cool-5 | `#edeff0` | Headings, values, body | 11.8:1 |
| `--text-secondary` | gray-cool-20 | `#c6cace` | Supporting copy, nav, alert text | 8.3:1 |
| `--text-muted` | gray-cool-30 | `#a9aeb1` | Labels, units, credits | 6.1:1 |
| `--text-inverse` | gray-90 | `#1b1b1b` | Text on light fills | — |

`--text-muted` is the floor on `--bg-panel`, and only there: on `--bg-panel-raised` it is
4.3:1, so text on raised surfaces uses `--text-secondary` or brighter.

### Brand and semantic

| Token | USWDS | Hex | Use |
| --- | --- | --- | --- |
| `--color-primary` | blue-30v | `#58b4ff` | Links, active nav, selected text, station hover |
| `--color-primary-strong` | blue-40v | `#2491ff` | Selected borders, hover |
| `--color-primary-fill` | blue-50v | `#0076d6` | Filled `usa-button` (white label 4.6:1) |
| `--color-primary-dim` | blue-30v @ 16% | — | Tint behind selected controls |
| `--focus-color` | blue-40v | `#2491ff` | Focus outline |
| `--color-info` | cyan-30v | `#00bde3` | Info alert bar and icon |
| `--color-accent` | gold-20v | `#ffbe2e` | Warning alert, delayed data |
| `--color-positive` | green-cool-20v | `#70e17b` | Online/current status dot |
| `--color-critical` | red-warm-30v | `#f39268` | Error text, bar and icon; stale data |

One accent rule: `--color-primary` is the only saturated hue used decoratively. Cyan,
gold, green and red are **semantic only**: they convey state, never visual interest.

The one exception is the `/3d` viewport gizmo: its six axis balls are colored on the
X/Y/Z convention (red/green/blue) rather than the product palette. That convention is an
instrument affordance — it tells you which way you're looking, the same job an aircraft
attitude indicator's colors do — not a decorative accent, so the one-accent rule does not
apply to it.

### Hazard palette

The one-accent rule cannot express the severe-weather alert overlay: it draws four
simultaneous hazard classes, and which class a polygon belongs to is the single most
important thing about it. These four hues are exempt, on the same grounds as the `/3d` axis
gizmo above — hazard color is an instrument convention read pre-attentively, matching what
every other weather product does, not decoration.

| Token | Hex | Alert class |
| --- | --- | --- |
| `--hazard-tornado-warning` | `#E23B3B` | Tornado warning |
| `--hazard-severe-warning` | `#F0A32E` | Severe thunderstorm warning |
| `--hazard-tornado-watch` | `#E8D44D` | Tornado watch |
| `--hazard-severe-watch` | `#3FBF8F` | Severe thunderstorm watch |

All four clear 3:1 against `--bg-canvas`, the §6 floor for non-text UI boundaries. They are
the **only** colors exempt from the one-accent rule, and they may appear **only** on the
alert overlay and its legend — never as a decorative fill, a chart color, or a second
semantic. Adding a fifth hazard hue means adding a fifth alert class, nothing else.

The radar color ramp itself is not part of this palette. It is supplied by the backend per
product (`ProductInfo.colors`) and rendered verbatim, so the legend can never disagree with
the tiles.

---

## 3. Typography

### Families

```
--font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
--font-mono: ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
```

Two families, no webfonts (the USWDS "system" stack). The mono is reserved for **machine
values only**: station IDs, timestamps, numeric readouts, legend break values. Prose is
never mono.

### Weights

- `400`: body copy and long-form text.
- `500`/`600`: UI labels, nav, buttons, control labels.
- `700`: headings and the site name (the USWDS heading weight).

### Scale

In rem, with fixed line heights.

| Token | Size | Line height | Use |
| --- | --- | --- | --- |
| `--text-2xs` | 0.625rem / 10px | 1.4 | Legend break values, dense numerics |
| `--text-xs` | 0.75rem / 12px | 1.45 | Labels, credits, attribution |
| `--text-sm` | 0.8125rem / 13px | 1.5 | Secondary copy, nav, form controls |
| `--text-base` | 0.875rem / 14px | 1.55 | Body |
| `--text-lg` | 1.125rem / 18px | 1.35 | Panel titles |
| `--text-xl` | 1.375rem / 22px | 1.2 | Wordmark, page title |

### Case and tracking

Sentence case everywhere, with no letter-spacing, including the site name and status strings
("Live", "Data 14m old"). Uppercase appears only inside codes (`KTLX`, `REF`).

---

## 4. Spacing and layout

### Spacing scale

4px base unit. Use only these steps; do not invent intermediate values.

| Token | Value |
| --- | --- |
| `--space-1` | 4px |
| `--space-2` | 8px |
| `--space-3` | 12px |
| `--space-4` | 16px |
| `--space-5` | 20px |
| `--space-6` | 24px |
| `--space-8` | 32px |
| `--space-12` | 48px |

### Radii and elevation

| Token | Value | Use |
| --- | --- | --- |
| `--radius-sm` | 2px | Inputs, pills, swatch strip, alerts (USWDS `sm`) |
| `--radius-md` | 4px | Panels, tiles (USWDS `md`) |
| `--radius-lg` | 8px | Dialogs (USWDS `lg`) |
| `--shadow-panel` | `0 8px 16px rgba(0, 0, 0, 0.4)` | Floating overlays (USWDS `shadow-3` geometry) |

One shadow token. Depth is expressed by blur and border, never by stacked shadows or
offset "hard" shadows.

### Screen regions

The page is laid out as **docked regions that never overlap** (ADR-0048): the masthead, the
control panel and the map area are flex siblings, and the guide chat docks to the right of
all three (ADR-0045). Only the map area carries floating elements (legends, attribution,
progress band), and each owns its own edge or corner of it. A non-interactive cursor
tooltip floats above everything.

The cursor tooltip is exempt from the no-overlap invariant, but only because it is
`pointer-events: none` and transient: it appears next to the pointer, tracks it, and
disappears on `mouseout`, so it can never trap focus or intercept a click meant for
something beneath it. It must never contain a control — the moment it needs to be
clickable, it has to become a real region instead.

The `/3d` scene occupies the same map-area region `#map` does on `/`; the control panel
and map-area rules below apply on `/3d` unchanged. The one addition is the viewport
gizmo, which takes the one corner no region claims — canvas top-right, below the
masthead — and, like the tooltip, carries no chrome of its own.

In the `/3d` scene, the ground reference (grid, range rings and state outlines) is chrome
and always paints beneath radar data. Its render order is explicit rather than left to
depth sorting because the lowest sweep is coplanar with the ground near the radar.

```
┌──────────────────────────────────────────────────┐
│  MASTHEAD              (top, full width, 56px)   │
├──────────────────────────────────────────────────┤
├────────────┬─────────────────────────────────────┤
│ CONTROL    │                                     │
│ PANEL      │            MAP AREA                 │
│ 320px      │        (fills all remaining)        │
│ ▸ Radar    │                                     │
│ ▸ Overlays │                       ┌───────────┐ │
│ ▸ Basemap  │                       │ legends   │ │
│            │  ATTRIBUTION          └───────────┘ │
└────────────┴─────────────────────────────────────┘

Phone (≤ 680px):            ┌──────────────────────┐
                            │ MASTHEAD             │
                            ├──────────────────────┤
                            │ MAP AREA  ┌────────┐ │
                            │           │legends │ │
                            │           └────────┘ │
                            │ ATTRIBUTION          │
                            ├──────────────────────┤
                            │ (open section,       │
                            │  ≤ 60dvh, scrolls)   │
                            ├──────────────────────┤
                            │Radar|Overlays|Basemap│
                            └──────────────────────┘
```

Rules:

1. **The control panel holds every map control** (`components/ControlPanel.tsx`), as one
   list of sections (Radar, Overlays, Basemap) that drives both layouts, so desktop and
   phone never drift apart. Nothing interactive floats over the map except MapLibre's own
   attribution toggle.
2. **Desktop: a docked left sidebar**, `--rail-width` (320px), opaque `--bg-panel` with a
   right hairline. Each section is a native `<details>` disclosure (see Control group); its
   body scrolls internally. A header button collapses it to a `--rail-collapsed-width`
   (72px) rail of icon + text-label buttons, one per section; choosing one expands the
   sidebar with that section open and focused. Rail labels are always visible, never
   tooltip-only.
3. **Phone: a bottom sheet.** The map fills the space between masthead and sheet. The sheet
   is a tab bar (icon + label, ≥ 56px tall) that opens one section at a time above itself,
   capped at 60dvh and scrolling; tapping the open tab or the hide button closes it. The
   sheet is in flow, not over the map, so opening it shrinks the map instead of covering
   the attribution. The guide chat stays a full-screen panel opened from the masthead.
4. **Map-area floats.** Legends stack bottom-right (top-right on phones, where the
   attribution spans the bottom), `--gutter` from the edges, at most `--overlay-rail-width`
   wide, scrolling when they outgrow the map. The attribution owns bottom-left and caps its
   width against the legend column using container units of the map area. Never pin a
   second element to a corner with its own offset; add it to the corner's stack instead.
5. **Gutter**: floats sit `--space-4` (16px) from the map area's edges; `--space-3` on phones.
6. **Foreground progress band**: while a user-requested radar, composite, volume or
   cross-section operation is running, a non-interactive band owns the map area's bottom.
   Attribution and legends shift above it from the shared height token. It disappears on
   completion or failure; background polling never claims this region.
7. **Touch**: below 680px every control is at least 44px tall (buttons, fields, choice
   rows, icon buttons).

### Z-index scale

Never write a raw z-index. Use these tokens; ties between siblings are a layout bug, not
something to resolve with DOM order.

| Token | Value | Layer |
| --- | --- | --- |
| `--z-map` | 0 | Map canvas |
| `--z-map-ctrl` | 10 | MapLibre controls and attribution |
| `--z-overlay` | 20 | Readout rail, overlay rail |
| `--z-tooltip` | 25 | Cursor tooltip |
| `--z-masthead` | 30 | Masthead |
| `--z-modal` | 40 | Dialogs |

---

## 5. Component conventions

### Panel (base for every overlay)

`--bg-scrim` + blur, 1px `--border-default`, `--radius-md`, `--shadow-panel`, `--space-4`
padding. A panel opens with a **kicker** naming its machine identity (the site ID, or the
view name before one is chosen) in `--font-mono` `--text-xs` `--text-muted`, then its title
at `--text-lg`/700. Panels are quiet: no colored headers, no filled title bars.

### Data list

Label/value rows inside a panel. Label left in `--text-xs` `--text-muted`; value
right in `--font-mono` `--text-sm` `--text-primary`. Rows are separated by a
`--border-subtle` hairline, `--space-2` vertical padding; the last row has no rule. Missing
values render as `—`, never as an empty cell.

### Buttons

- **Primary**: `usa-button`, `--color-primary-fill` with a white label (4.6:1); hover
  `--color-primary-fill-hover`.
- **Secondary**: `usa-button usa-button--outline usa-button--inverse`, a 1px inset
  `--border-control` ring and `--text-primary` label. Hover: `--bg-panel-raised` +
  `--border-strong`. Pressed/expanded: `--color-primary-dim` tint, `--color-primary-strong`
  ring, `--color-primary` label. A secondary button floating over the map keeps
  `--bg-scrim` under that tint.
- **Segmented**: `usa-button-group--segmented`; the filled segment is the current choice.
- **Icon** (`iconBtn` in `ui.ts`): a borderless 36px square, `--text-secondary` glyph,
  `--bg-panel-raised` on hover, the primary tint when pressed/expanded. Only for universal
  glyphs (close, add, history, settings gear); it always carries `aria-label` and a matching
  `title`. Anything less universal gets a visible text label (ADR-0047).

One primary button per view. Everything else is secondary or icon, so the primary action
stays the obvious one.

USWDS makes every `usa-button` full width below 480px; chrome buttons (masthead, basemap,
3D presets, dialog footer) reset to `width: auto`. Sentence case, verb labels, no
icon-only buttons without an `aria-label`. Disabled
buttons drop to `--text-muted` with `cursor: not-allowed`; controls awaiting a response use
`cursor: progress` and keep their label.

### Form controls

`usa-input` and `usa-select`: `--bg-inset` fill, `--border-control`, `--radius-sm`,
`--space-2` padding, `--text-sm`, with a light chevron on selects. Their `usa-label`/
`usa-legend` (`.panel-label`, `--text-sm`/600 `--text-secondary`) sits above, with an
optional mono value on the right. Full width inside a panel. `usa-range` uses a
`--border-control` track and a `--color-primary` thumb, and always shows its value.

The basemap is the one exception: its five choices are a radio list in its own control
panel section, where they cost no extra height while the section is closed (ADR-0048).
Other mutually-exclusive choices (sweep, product) are a single `<select>` dropdown
with this same recipe, not a radio group — a dropdown scales to any number of options
without growing the panel's height, up to about 20 options. Beyond that, scrolling a
native `<select>` stops being usable — use a combobox instead (below). A set of
independent, non-exclusive overlay toggles is an **overlay list** (below).

### Overlay list

Independent, non-exclusive map overlays render in the product picker as one fieldset
(legend "Overlays") of checkbox rows, grouped under small `--text-xs`/600 `--text-muted`
headings: Radar, Hazards, Atmosphere, Reference. Spacing between groups, not a border per
row, carries the structure (ADR-0047). A row is the checkbox, the label naming what the
layer shows ("Warnings (TOR/SVR)", "Instability (MLCAPE)"), and the issuing source right-
aligned in `--text-xs` `--text-muted` ("NWS", "SPC"). Never lead a label with the agency.
Row: `--space-2` horizontal / 6px vertical padding, `--radius-sm`, `--bg-panel-raised` on
hover, and the shared focus outline when its checkbox has keyboard focus. The checkbox
alone shows on/off; there is no count of active layers.

### Control group

Each control panel section on desktop is a native `<details>`. Radar and Overlays start
open; Basemap starts closed. The summary row (`--text-sm`/600 title, chevron that flips when
open, `--bg-panel-raised` on hover) shows a live value summary right-aligned in
`--font-mono` `--text-xs` `--text-muted` only while the section is closed ("KLWX · REF",
"3 on", "Dark"; "Error" when a layer failed). Its contents follow the form-control recipe. A
one-line `<select>` is never wrapped in a control group because the disclosure would add
height rather than save it.

### Status callout

Every status message renders through `components/StatusMessage.tsx` as `usa-alert
usa-alert--slim usa-alert--{info|warning|error}` with `role="status"`. Recipe: the state
tint (`--color-info-dim`, `--color-accent-dim`, `--color-critical-dim`) layered over an
**opaque `--bg-panel`**, so imagery under a translucent panel can never lower its
contrast. A 0.25rem left bar and a 1rem icon in the state color, `--radius-sm`, and
`--text-sm` in `--text-secondary` (`--color-critical` for errors; 5.0:1). The body is
cleared of USWDS's light fill and white text. Its left padding (`--space-3` + 1rem icon +
`--space-2`) clears the icon, and children carry no indent of their own. Do not reset
`.usa-alert__text` margins in a way that reintroduces an indent, and do not move the
icon.

### Data freshness

The masthead's system menu lists every constantly updating source on screen under a
"Data freshness" heading, one row per source (radar volume, GOES, NWS alerts, SPC rasters,
daily basemaps), using the same row recipe as service status. Each row is a status dot, the
source name (with an optional `--text-2xs` note beneath), and its age plus a state word.
Age is judged against the source's own cadence: under 1.5 cadences is **Current**
(`--color-positive`), up to 3 is **Delayed** (`--color-accent`), beyond is **Out of date**
(`--color-critical`). A retained copy served while the upstream is failing is never
Current. Sources with no fixed cadence (an issued outlook, a daily composite) show their
age or date in `--text-muted` and are not judged. The masthead shows one summary item, a
dot plus words, naming the worst problem first: "Service degraded", then "Data 14m old"
(the worst judged source when it is not Current), then "Status unknown", otherwise "Live".
Staleness is therefore visible without opening the menu, and color is always paired with
text. The auto-refresh countdown lives inside the menu ("Next refresh in 46 s"), never in
the bar (ADR-0047). Pages register sources through
`lib/data-age.ts`; do not add per-page age badges.

### Feature progress

The bottom foreground-work band reports discrete completed, active and pending steps rather
than a made-up time estimate. It uses the panel scrim, the primary color only for completed
work, and text naming the current step. It is a `progressbar` with an explicit step count so
screen-reader users receive the same state. It is reserved for a direct user action or the
initial page load, never routine refreshes or background feed polling.

### Cursor tooltip

The panel recipe at `--space-2` padding, `--text-xs`, values in `--font-mono`. Offset
14px from the pointer on both axes, flipped to the opposite side of the pointer (not
clamped to the viewport edge) whenever the cursor is within 200px of that edge, so the
tooltip is never clipped or forced to overlap the pointer it is describing. Positioned
`fixed`, `pointer-events: none`, `z-index: var(--z-tooltip)`.

The `/3d` cursor tooltip follows the data-list label/value rows and may add range,
azimuth, AGL altitude, MSL altitude and the active radar product's label/unit. Its two
altitude rows are intentionally always rounded whole meters and ignore the active unit
toggle: beam heights are most legible at meter precision across the tens-to-low-thousands
of meters normally inspected in the volume. Range continues to use the active unit
system, and a missing station altitude renders the MSL value as `—`.

### Combobox

The searchable variant of the `<select>` recipe, for choices too numerous to scroll (the
143-station catalog). The input keeps the same `--bg-inset` / `--border-control` /
`--radius-sm` recipe as any other form control. Its popup is a `--bg-panel` sheet at
`--shadow-panel`, capped at 9 rows and scrollable beyond that, with `--bg-panel-raised`
on the active row and the matched substring set in `--color-primary`. Station rows show
the code in `--font-mono` and the city in `--text-secondary`, left- and right-aligned in
the row respectively. Arrow keys move the active row, Enter commits it, Escape reverts
the query to the current selection without committing.

### Focus

The USWDS treatment, globally: `outline: 0.25rem solid var(--focus-color)` (blue-40v,
4.3:1 on panel) with no offset. Checkbox/radio boxes take the outline 0.25rem out from the
box. Applied via `:focus-visible` on every interactive element. Never remove an outline
without replacing it.

### Overlays over the map

Legends and other map-anchored panels use the panel recipe but tighter padding
(`--space-3`) and `--text-xs` labels, because they compete with imagery. Color ramps render
as a single `--radius-sm` strip of equal-width swatches with break values right-aligned
beneath the boundary they mark.

### 3D altitude reference

The persistent `/3d` altitude reference is a compact panel in the bottom-right overlay
rail, adjacent to the product legend in normal flow. It is not canvas-anchored: altitude
is readout chrome, and keeping it in the existing rail preserves the canvas and prevents
fixed overlays from competing for an edge. It uses the map-overlay panel recipe with
`--space-3` padding, a single vertical `--radius-sm` ruler strip, and right-aligned tick
labels in `--font-mono` at `--text-xs`, adapting its minimum and maximum to the visible
sweeps' beam heights at their data limits.

The reference remains a true, unscaled meter ruler while vertical exaggeration stretches
the scene, and shows `×N vertical exaggeration` as a small muted note rather than moving
ticks into visually stretched but numerically misleading positions. Its ticks, like the
3D cursor tooltip's altitude rows, always use rounded whole meters and intentionally
ignore the active unit toggle; other scene distances continue to use that toggle.

### Station markers

Each of the 143 catalog sites renders as a gray pill naming its code (e.g. `KFCX`), not a
colored dot: a plain `--bg-inset` fill, 1px `--border-default`, `--radius-sm`, `--text-2xs`
`--font-mono`/500 in `--text-secondary`, following the data-list convention for a machine
value. Hover and keyboard focus swap the border and text to `--color-primary`/
`--text-primary` — the one place the marker takes on the accent, so a site reads as
selectable without every marker competing with the radar imagery beneath it.

Like the range ring labels, these are DOM markers rather than a symbol layer (no `glyphs`
endpoint on the raster basemaps) but, unlike the labels, they are interactive: they are the
map's primary control for picking a radar site, so `pointer-events` stays at its default
rather than `none`, and each is a `<button>` with an `aria-label` naming the full site (code
and city) for screen readers.

### Station reference overlay

Range rings and azimuth spokes drawn around the selected radar site, in the map-canvas
region at `--z-map`, above the radar raster and state lines but below weather alerts. It is
the first thing a station selection produces — it needs no network data — so it must never
wait on radar imagery.

Rings at 50/100/150/200 km and spokes every 30° out to the outermost ring, all as hairlines
in `--color-primary` at 0.35 opacity: present enough to read as a scale, faint enough that
reflectivity above it stays legible. Distance labels sit at the top of each ring in
`--text-2xs` `--font-mono` `--text-muted` on a `--bg-scrim` pill at `--radius-sm`, following
the data-list convention for numerics, and always in the active unit system.

Because MapLibre paint properties cannot read CSS custom properties, the line color is the
one place `--color-primary` appears as a literal; it must be changed in step with the token.
Labels are DOM markers, not a symbol layer — the raster basemaps expose no `glyphs`
endpoint — and are `pointer-events: none` so they cannot intercept a station click.

### Severe weather alert overlay

Active tornado and severe thunderstorm warnings and watches, drawn as polygons in the
map-canvas region. They sit **above** the radar raster, state lines, and station reference,
and **below** the station markers: an alert must not be buried by imagery, but it must never
swallow the site markers that are the map's primary control. Watches paint below warnings.
The shared ordering helper reasserts the complete basemap → CAPE → Day 1 → radar → state
lines → station reference → watches → warnings → stations stack whenever an asynchronous
layer arrives.

Warnings use the storm-based geometry NWS drew. Watches use each alert's authoritative NWS
`affectedZones` county/forecast/marine geometry, never free-text place-name geocoding; all
zone pieces share one watch identity so the legend and hover UI still describe one watch.

Each class draws a `--hazard-*` fill at 0.14 opacity under a 1.5–2px outline in the same
hue. Warnings are solid and 2px; watches are dashed and 1.5px. The dash carries the
warning/watch distinction on its own so the overlay never depends on color alone (§6), and
warnings paint after the watches that contain them so a warning is never hidden inside its
own watch box.

Hovering a polygon adds a row to the **cursor tooltip** rather than opening a popup, keeping
the interaction inside the one region already sanctioned as non-interactive; the row names
the class and the time remaining, which is what a reader needs, rather than an absolute
expiry they would have to subtract from. Warning polygons and watches have independent
**overlay tiles** in the right-side product picker and are on by default.

Like the station reference overlay, its colors are duplicated as literals in
`frontend/lib/alerts.ts` because MapLibre paint properties cannot read CSS custom
properties. **The literals and the `--hazard-*` tokens must change together** or the legend
will disagree with the polygons it describes.

### Alert legend

Names the hazard classes currently on the map, one row each, with a live count. A child of
the bottom-right overlay rail above the product legend, in normal flow per §4 rule 3 — never
pinned to the corner with its own offset. It uses the map-overlay panel recipe (`--space-3`
padding, `--text-xs`), a short rule in the class's hazard color as its swatch (solid or
dashed, matching the polygon), and the count right-aligned in `--font-mono` at `--text-2xs`
per the data-list convention. Counts are unique alert identities rather than zone-feature
counts. It renders only when at least one visible alert is active, so quiet weather costs no
chrome.

### Attribution and credit

All data and imagery credit lives in one place: MapLibre's own attribution control,
bottom-left, at `--text-xs` `--text-muted` on a `--bg-scrim` pill with `--radius-sm`. Its
content is generated from the sources of the visible layers, so **every map source must
declare its own `attribution`**, kept short because it wraps on phones ("Radar: NOAA
NEXRAD", "Alerts: NOAA NWS"), and none may be hand-duplicated in markup. Map views have no separate
site footer or data-source line (ADR-0047). There is no "visualized by" credit.

Neither carries borders or weight above 400.

---

## 6. Accessibility floor

- Text contrast ≥ 4.5:1; non-text UI boundaries ≥ 3:1.
- Every control reachable and visibly focusable by keyboard.
- Status and error messages live in a `role="status"` region so changes are announced.
- Decorative swatches and icons are `aria-hidden`; the legend carries an
  `aria-label` naming the product it describes.
- Nothing conveys meaning by color alone — the status dot is paired with text.
