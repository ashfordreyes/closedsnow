import { useEffect, useRef } from "react";
import { useLowPower } from "../lib/low-power";
import { useUnits, type UnitSystem } from "../lib/units";
import { btnFilled, btnOutline } from "../../ui";

const UNIT_CHOICES: { value: UnitSystem; label: string }[] = [
  { value: "metric", label: "Metric" },
  { value: "imperial", label: "Imperial" },
];

/** Native modal dialog. Every control applies immediately, so the only action is Close. */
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
    <dialog ref={dialog} onClose={onClose} aria-labelledby="settings-title"
      className="storm m-auto w-[min(360px,calc(100vw-2rem))] rounded-lg border border-storm-border bg-storm-panel p-6 text-storm-text shadow-panel backdrop:bg-black/60">
      <form method="dialog" className="grid gap-4">
        <h2 id="settings-title" className="m-0 text-lg font-bold">Settings</h2>
        <fieldset className="m-0 min-w-0 border-0 p-0">
          <legend className="text-storm-sm font-semibold text-storm-text-secondary">Units</legend>
          <ul className="m-0 mt-2 flex list-none gap-1 p-0">
            {UNIT_CHOICES.map((choice) => (
              <li key={choice.value} className="flex-1">
                <button type="button" aria-pressed={units === choice.value}
                  className={`${units === choice.value ? btnFilled : btnOutline} w-full`}
                  onClick={() => setUnits(choice.value)}>{choice.label}</button>
              </li>
            ))}
          </ul>
        </fieldset>
        <label className="flex cursor-pointer items-center gap-3 text-storm-sm" htmlFor="settings-low-power">
          <input id="settings-low-power" type="checkbox" className="size-4 accent-storm-primary" checked={lowPower} onChange={(event) => setLowPower(event.target.checked)} />
          Low-power rendering
        </label>
        <div className="flex justify-end border-t border-storm-border-subtle pt-4">
          <button className={btnFilled} type="submit">Close</button>
        </div>
      </form>
    </dialog>
  );
}
