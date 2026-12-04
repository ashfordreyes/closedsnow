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
    <section className="feature-progress" aria-label={progress.label}>
      <div className="feature-progress-heading">
        <span>{progress.label}</span>
        <span>Step {activeStep + 1} of {progress.steps.length}</span>
      </div>
      <div
        className="feature-progress-track"
        role="progressbar"
        aria-valuemin={1}
        aria-valuemax={progress.steps.length}
        aria-valuenow={activeStep + 1}
        aria-valuetext={`Step ${activeStep + 1} of ${progress.steps.length}: ${progress.steps[activeStep]}`}
      >
        {progress.steps.map((step, index) => (
          <span key={step} data-state={index < activeStep ? "complete" : index === activeStep ? "active" : "pending"}>
            <i aria-hidden="true" />
            <b>{step}</b>
          </span>
        ))}
      </div>
    </section>
  );
}
