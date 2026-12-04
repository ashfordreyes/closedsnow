/** usa-alert--slim status callout. `role` stays `status` for every variant (DESIGN.md §6):
 *  these messages report background state, they never interrupt. */
export default function StatusMessage({ variant = "info", children }: { variant?: "info" | "warning" | "error"; children: React.ReactNode }) {
  return (
    <div className={`usa-alert usa-alert--slim usa-alert--${variant}`} role="status">
      <div className="usa-alert__body"><p className="usa-alert__text">{children}</p></div>
    </div>
  );
}
