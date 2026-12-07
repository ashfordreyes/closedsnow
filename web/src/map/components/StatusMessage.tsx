const base = "mt-3 rounded-r-xs border-l-4 px-3 py-2 text-storm-sm leading-snug";
// Each tint is layered over the opaque panel color, so a bright basemap showing through the
// scrim can never pull the text below 4.5:1.
const variants = {
  info: "border-storm-info bg-[linear-gradient(rgb(0_189_227/0.12),rgb(0_189_227/0.12)),var(--color-storm-panel)] text-storm-text-secondary",
  warning: "border-storm-accent bg-[linear-gradient(rgb(255_190_46/0.14),rgb(255_190_46/0.14)),var(--color-storm-panel)] text-storm-text-secondary",
  error: "border-storm-critical bg-[linear-gradient(rgb(213_67_9/0.2),rgb(213_67_9/0.2)),var(--color-storm-panel)] text-storm-critical",
};

/** Slim status callout. `role` stays `status` for every variant (docs/storm-watch-design.md §6):
 *  these messages report background state, they never interrupt. */
export default function StatusMessage({ variant = "info", children }: { variant?: keyof typeof variants; children: React.ReactNode }) {
  return (
    <div className={`${base} ${variants[variant]}`} role="status">
      <p className="m-0">{children}</p>
    </div>
  );
}
