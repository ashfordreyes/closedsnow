"use client";

import { useEffect, useRef, useState } from "react";

export type Basemap = "standard" | "nasa" | "satellite" | "roads" | "goes";

type BasemapPickerProps = { value: Basemap; onChange: (next: Basemap) => void };

export const BASEMAP_LABELS: Record<Basemap, string> = {
  standard: "Esri dark gray canvas",
  nasa: "MODIS Terra true color",
  satellite: "Esri World Imagery",
  roads: "Esri World Transportation",
  goes: "GOES-East/West IR",
};

/** The one documented exception to the attribution corner's exclusivity (DESIGN.md §4
 *  rule 4): a single button naming the active basemap, layered above the strip rather
 *  than inside it, opening a usa-radio list. */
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
    <div className="basemap-picker" ref={root}>
      {open && (
        <fieldset className="usa-fieldset basemap-picker-flyout" id="basemap-picker-options">
          <legend className="usa-legend panel-label">Basemap</legend>
          {(Object.keys(BASEMAP_LABELS) as Basemap[]).map((choice) => (
            <div key={choice} className="usa-radio">
              <input className="usa-radio__input" id={`basemap-${choice}`} type="radio" name="basemap" value={choice}
                checked={value === choice} onChange={() => onChange(choice)} />
              <label className="usa-radio__label" htmlFor={`basemap-${choice}`}>{BASEMAP_LABELS[choice]}</label>
            </div>
          ))}
        </fieldset>
      )}
      <button
        ref={toggle}
        type="button"
        className="usa-button usa-button--outline usa-button--inverse basemap-picker-toggle"
        aria-expanded={open}
        aria-controls="basemap-picker-options"
        onClick={() => setOpen((current) => !current)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 2.5L21.5 8L12 13.5L2.5 8ZM2.5 12L4.6 10.8L12 15.1L19.4 10.8L21.5 12L12 17.5ZM2.5 16L4.6 14.8L12 19.1L19.4 14.8L21.5 16L12 21.5Z" />
        </svg>
        Basemap: {BASEMAP_LABELS[value]}
      </button>
    </div>
  );
}
