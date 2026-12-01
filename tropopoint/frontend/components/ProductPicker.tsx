import StatusMessage from "./StatusMessage";

export type ProductToggle = {
  id: string;
  label: string;
  active: boolean;
  onToggle: () => void;
};

type ProductPickerProps = { toggles: ProductToggle[]; errors: string[] };

/** Independent map overlays: one usa-checkbox tile each, so every overlay shows its own
 *  on/off state, and the legend counts how many are on. */
export default function ProductPicker({ toggles, errors }: ProductPickerProps) {
  const activeCount = toggles.filter((toggle) => toggle.active).length;
  return (
    <section className="product-picker">
      <fieldset className="usa-fieldset">
        <legend className="usa-legend panel-label">Overlays <span className="panel-label-value">{activeCount} of {toggles.length} on</span></legend>
        <div className="overlay-tiles">
          {toggles.map((toggle) => (
            <div key={toggle.id} className="usa-checkbox">
              <input className="usa-checkbox__input usa-checkbox__input--tile" id={`overlay-${toggle.id}`} type="checkbox" checked={toggle.active} onChange={toggle.onToggle} />
              <label className="usa-checkbox__label" htmlFor={`overlay-${toggle.id}`}>{toggle.label}</label>
            </div>
          ))}
        </div>
      </fieldset>
      {errors.map((message) => <StatusMessage key={message} variant="warning">{message}</StatusMessage>)}
    </section>
  );
}
