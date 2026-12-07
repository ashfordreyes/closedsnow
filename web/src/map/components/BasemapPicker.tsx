
import { useEffect, useRef, useState } from "react";
import { btnOutline, panelLabel } from "../ui";

export type Basemap = "standard" | "nasa" | "satellite" | "roads" | "goes";

type BasemapPickerProps = { value: Basemap; onChange: (next: Basemap) => void };

export const BASEMAP_LABELS: Record<Basemap, string> = {
  standard: "Esri dark gray canvas",
  nasa: "VIIRS true color",
  satellite: "Esri World Imagery",
  roads: "Esri World Transportation",
  goes: "GOES-East/West IR",
};

/** The one documented exception to the attribution corner's exclusivity (docs/storm-watch-design.md §4
 *  rule 4): a single button naming the active basemap, layered above the strip rather
 *  than inside it, opening a radio list. */
export default function BasemapPicker({ value, onChange }: BasemapPickerProps) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);

  // Dismiss like the settings dialog: Escape (returning focus to the toggle) or a
  // pointer press anywhere outside the picker.
  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setOpen(false);
      toggle.current?.focus();
    }
    function onPointerDown(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  return (
    <div className="fixed bottom-[calc(var(--attribution-strip)+0.5rem)] left-[var(--gutter)] z-10 max-[680px]:static max-[680px]:m-4 group-data-[progress]/s:bottom-[calc(var(--attribution-strip)+0.5rem+var(--feature-progress-height))]" ref={root}>
      {open && (
        <fieldset id="basemap-picker-options" className="absolute bottom-[calc(100%+0.5rem)] left-0 m-0 w-[260px] rounded-sm border border-storm-border bg-storm-panel px-4 pb-4 pt-3 shadow-panel max-[680px]:static max-[680px]:mb-2 max-[680px]:w-full">
          <legend className={`${panelLabel} !mt-0`}>Basemap</legend>
          {(Object.keys(BASEMAP_LABELS) as Basemap[]).map((choice) => (
            <label key={choice} htmlFor={`basemap-${choice}`} className="mt-2 flex cursor-pointer items-center gap-3 text-storm-sm text-storm-text">
              <input id={`basemap-${choice}`} type="radio" name="basemap" value={choice} className="size-4 accent-storm-primary"
                checked={value === choice} onChange={() => onChange(choice)} />
              {BASEMAP_LABELS[choice]}
            </label>
          ))}
        </fieldset>
      )}
      <button
        ref={toggle}
        type="button"
        className={`${btnOutline} bg-storm-scrim backdrop-blur-md aria-expanded:bg-[linear-gradient(rgb(88_180_255/0.15),rgb(88_180_255/0.15)),var(--color-storm-panel)]`}
        aria-expanded={open}
        aria-controls="basemap-picker-options"
        onClick={() => setOpen((current) => !current)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true" className="size-4 flex-none fill-current">
          <path d="M12 2.5L21.5 8L12 13.5L2.5 8ZM2.5 12L4.6 10.8L12 15.1L19.4 10.8L21.5 12L12 17.5ZM2.5 16L4.6 14.8L12 19.1L19.4 14.8L21.5 16L12 21.5Z" />
        </svg>
        Basemap: {BASEMAP_LABELS[value]}
      </button>
    </div>
  );
}
