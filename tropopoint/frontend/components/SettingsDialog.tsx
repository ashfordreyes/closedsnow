"use client";
import { useEffect, useRef } from "react";
import { useLowPower } from "../lib/low-power";
import { useUnits, type UnitSystem } from "../lib/units";

const UNIT_CHOICES: { value: UnitSystem; label: string }[] = [
  { value: "metric", label: "Metric" },
  { value: "imperial", label: "Imperial" },
];

/** Native modal dialog with the usa-modal heading/footer layout. Every control applies
 *  immediately, so the only action is Close. */
export default function SettingsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [units, setUnits] = useUnits();
  const [lowPower, setLowPower] = useLowPower();
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (open && !node.open) node.showModal();
    if (!open && node.open) node.close();
  }, [open]);
  return (
    <dialog ref={dialog} className="settings-dialog" onClose={onClose} aria-labelledby="settings-title">
      <form method="dialog">
        <h2 id="settings-title" className="settings-title">Settings</h2>
        <fieldset className="usa-fieldset">
          <legend className="usa-legend">Units</legend>
          <ul className="usa-button-group usa-button-group--segmented">
            {UNIT_CHOICES.map((choice) => (
              <li key={choice.value} className="usa-button-group__item">
                <button type="button" aria-pressed={units === choice.value}
                  className={`usa-button${units === choice.value ? "" : " usa-button--outline usa-button--inverse"}`}
                  onClick={() => setUnits(choice.value)}>{choice.label}</button>
              </li>
            ))}
          </ul>
        </fieldset>
        <div className="usa-checkbox">
          <input className="usa-checkbox__input" id="settings-low-power" type="checkbox" checked={lowPower} onChange={(event) => setLowPower(event.target.checked)} />
          <label className="usa-checkbox__label" htmlFor="settings-low-power">Low-power rendering</label>
        </div>
        <div className="settings-footer">
          <button className="usa-button" type="submit">Close</button>
        </div>
      </form>
    </dialog>
  );
}
