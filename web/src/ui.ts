// Shared Tailwind recipes for every page (storm palette, ADR-0055). Whole class strings, so Tailwind can see them.
// Below 680px (touch) every control grows to at least 44px (ADR-0048).
export const panel = "bg-storm-scrim backdrop-blur-md border border-storm-border rounded-sm shadow-panel text-storm-text";
export const btn = "inline-flex cursor-pointer items-center justify-center gap-2 rounded-sm px-3 py-2 text-storm-sm font-semibold max-[680px]:w-auto max-[680px]:min-h-11";
export const btnFilled = `${btn} bg-storm-primary-fill text-white hover:bg-storm-primary-fill-hover`;
export const btnOutline = `${btn} text-storm-text shadow-[inset_0_0_0_1px_var(--color-storm-border-control)] hover:bg-storm-raised hover:shadow-[inset_0_0_0_1px_var(--color-storm-border-strong)] aria-pressed:bg-storm-primary/15 aria-pressed:text-storm-primary aria-pressed:shadow-[inset_0_0_0_1px_var(--color-storm-primary-strong)] aria-expanded:bg-storm-primary/15 aria-expanded:text-storm-primary aria-expanded:shadow-[inset_0_0_0_1px_var(--color-storm-primary-strong)]`;
/** Borderless square button for a universal glyph (close, add, settings). Always pair it with
 *  `aria-label` and a matching `title`; anything less universal gets a text label. */
export const iconBtn = "grid size-9 flex-none cursor-pointer place-items-center rounded-sm text-storm-text-secondary hover:bg-storm-raised hover:text-storm-text aria-pressed:bg-storm-primary/15 aria-pressed:text-storm-primary max-[680px]:size-11";
/** One checkbox or radio choice in a list (overlays, basemaps): the whole row is the target. */
export const choiceRow = "-mx-2 flex cursor-pointer items-center gap-3 rounded-sm px-2 py-1.5 text-storm-sm text-storm-text hover:bg-storm-raised has-[:focus-visible]:outline-4 has-[:focus-visible]:outline-storm-primary-strong max-[680px]:min-h-11";
export const panelLabel = "mt-4 flex w-full items-baseline justify-between gap-2 text-storm-sm font-semibold text-storm-text-secondary";
export const panelValue = "font-mono text-xs font-normal text-storm-text-muted";
export const field = "mt-2 block h-9 w-full rounded-xs border border-storm-border-control bg-storm-canvas p-2 text-storm-sm text-storm-text hover:border-storm-border-strong disabled:cursor-progress disabled:text-storm-text-muted max-[680px]:h-11";
export const legendHeading = "mb-2 flex justify-between text-xs font-semibold text-storm-text-secondary";
export const dataNote = "m-0 text-right text-xs text-storm-text-muted";
export const legendPanel = `${panel} w-full p-3`;
export const legendList = "grid list-none gap-1 p-0 m-0";
export const legendRow = "grid grid-cols-[1.25rem_1fr_auto] items-center gap-2 text-xs";
export const legendCount = "font-mono text-2xs font-normal text-storm-text-muted";
