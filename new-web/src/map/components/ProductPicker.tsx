import StatusMessage from "./StatusMessage";
import { panel, panelLabel, panelValue } from "../ui";

export type ProductToggle = {
  id: string;
  label: string;
  active: boolean;
  onToggle: () => void;
};

type ProductPickerProps = { toggles: ProductToggle[]; errors: string[] };

/** Independent map overlays: one checkbox tile each, so every overlay shows its own
 *  on/off state, and the legend counts how many are on. */
export default function ProductPicker({ toggles, errors }: ProductPickerProps) {
  const activeCount = toggles.filter((toggle) => toggle.active).length;
  return (
    <section className={`${panel} min-h-0 w-full flex-1 overflow-y-auto overscroll-contain p-3 max-[680px]:p-4`}>
      <fieldset className="m-0 min-w-0 border-0 p-0">
        <legend className={`${panelLabel} !mt-0`}>Overlays <span className={panelValue}>{activeCount} of {toggles.length} on</span></legend>
        <div className="mt-2 grid gap-1">
          {toggles.map((toggle) => (
            <label key={toggle.id} htmlFor={`overlay-${toggle.id}`}
              className="flex cursor-pointer items-center gap-3 rounded-sm border border-storm-border-control bg-storm-canvas px-3 py-2 text-storm-sm text-storm-text hover:border-storm-border-strong has-[:checked]:border-storm-primary-strong has-[:checked]:bg-[linear-gradient(rgb(88_180_255/0.16),rgb(88_180_255/0.16)),var(--color-storm-canvas)] has-[:focus-visible]:outline-4 has-[:focus-visible]:outline-storm-primary-strong">
              <input id={`overlay-${toggle.id}`} type="checkbox" checked={toggle.active} onChange={toggle.onToggle}
                className="size-4 shrink-0 accent-storm-primary" />
              {toggle.label}
            </label>
          ))}
        </div>
      </fieldset>
      {errors.map((message) => <StatusMessage key={message} variant="warning">{message}</StatusMessage>)}
    </section>
  );
}
