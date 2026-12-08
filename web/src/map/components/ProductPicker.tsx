import StatusMessage from "./StatusMessage";
import { choiceRow } from "../../ui";

export const OVERLAY_GROUPS = ["Radar", "Hazards", "Atmosphere", "Reference"] as const;

export type ProductToggle = {
  id: string;
  label: string;
  /** Issuing source, shown after the label in muted text ("NWS", "SPC"). */
  source?: string;
  group: (typeof OVERLAY_GROUPS)[number];
  active: boolean;
  onToggle: () => void;
};

type ProductPickerProps = { toggles: ProductToggle[]; errors: string[] };

/** Independent map overlays as grouped checkbox rows: the checkbox shows each overlay's
 *  on/off state, and spacing between groups (not a border per row) shows the structure.
 *  Rendered inside the control panel's "Overlays" section, which supplies the visible title. */
export default function ProductPicker({ toggles, errors }: ProductPickerProps) {
  return (
    <>
      <fieldset className="m-0 min-w-0 border-0 p-0">
        <legend className="sr-only">Overlays</legend>
        {OVERLAY_GROUPS.map((group) => {
          const rows = toggles.filter((toggle) => toggle.group === group);
          if (rows.length === 0) return null;
          const headingId = `overlay-group-${group.toLowerCase()}`;
          return (
            <div key={group} role="group" aria-labelledby={headingId} className="mt-3 first-of-type:mt-0">
              <h3 id={headingId} className="mb-1 text-xs font-semibold text-storm-text-muted">{group}</h3>
              {rows.map((toggle) => (
                <label key={toggle.id} htmlFor={`overlay-${toggle.id}`} className={choiceRow}>
                  <input id={`overlay-${toggle.id}`} type="checkbox" checked={toggle.active} onChange={toggle.onToggle}
                    className="size-4 shrink-0 accent-storm-primary" />
                  <span className="min-w-0 flex-1">{toggle.label}</span>
                  {toggle.source && <span className="text-xs text-storm-text-muted">{toggle.source}</span>}
                </label>
              ))}
            </div>
          );
        })}
      </fieldset>
      {errors.map((message) => <StatusMessage key={message} variant="warning">{message}</StatusMessage>)}
    </>
  );
}
