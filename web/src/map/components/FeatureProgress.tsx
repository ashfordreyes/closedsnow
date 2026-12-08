export type FeatureProgressState = {
  label: string;
  steps: readonly string[];
  activeStep: number;
};

/** A discrete progress band: it reports completed work without pretending to know a
 * percentage for network and rendering operations whose duration is unknowable. */
export default function FeatureProgress({ progress }: { progress: FeatureProgressState | null }) {
  if (!progress) return null;
  const activeStep = Math.min(Math.max(progress.activeStep, 0), progress.steps.length - 1);
  return (
    <section className="absolute inset-x-0 bottom-0 z-20 min-h-[var(--feature-progress-height)] border-t border-storm-border bg-storm-scrim px-5 pb-3 pt-2 backdrop-blur-md max-[680px]:px-3" aria-label={progress.label}>
      <div className="mb-2 flex justify-between text-xs text-storm-text-secondary">
        <span>{progress.label}</span>
        <span className="font-mono text-storm-text-muted">Step {activeStep + 1} of {progress.steps.length}</span>
      </div>
      <div
        className="grid gap-2 [grid-template-columns:repeat(auto-fit,minmax(0,1fr))]"
        role="progressbar"
        aria-valuemin={1}
        aria-valuemax={progress.steps.length}
        aria-valuenow={activeStep + 1}
        aria-valuetext={`Step ${activeStep + 1} of ${progress.steps.length}: ${progress.steps[activeStep]}`}
      >
        {progress.steps.map((step, index) => (
          <span key={step} className={`grid min-w-0 gap-1 text-xs ${index < activeStep ? "text-storm-text-secondary" : index === activeStep ? "text-storm-text" : "text-storm-text-muted"}`}>
            <i aria-hidden="true" className={`block h-1 rounded-xs ${index < activeStep ? "bg-storm-primary" : index === activeStep ? "bg-storm-primary-strong" : "bg-storm-border"}`} />
            <b className="truncate font-medium">{step}</b>
          </span>
        ))}
      </div>
    </section>
  );
}
