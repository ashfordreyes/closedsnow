import { choiceRow } from "../../ui";

export type Basemap = "standard" | "nasa" | "satellite" | "roads" | "goes";

// Named for what the map looks like; the providers are credited in the attribution strip.
export const BASEMAP_LABELS: Record<Basemap, string> = {
  standard: "Dark",
  satellite: "Satellite",
  roads: "Roads",
  goes: "Infrared (GOES)",
  nasa: "True color (VIIRS)",
};

/** The basemap choice as a radio list, rendered inside the control panel's "Basemap"
 *  section (ADR-0048), which supplies the visible title. */
export default function BasemapPicker({ value, onChange }: { value: Basemap; onChange: (next: Basemap) => void }) {
  return (
    <fieldset className="m-0 min-w-0 border-0 p-0">
      <legend className="sr-only">Basemap</legend>
      {(Object.keys(BASEMAP_LABELS) as Basemap[]).map((choice) => (
        <label key={choice} htmlFor={`basemap-${choice}`} className={choiceRow}>
          <input id={`basemap-${choice}`} type="radio" name="basemap" value={choice} className="size-4 shrink-0 accent-storm-primary"
            checked={value === choice} onChange={() => onChange(choice)} />
          {BASEMAP_LABELS[choice]}
        </label>
      ))}
    </fieldset>
  );
}
