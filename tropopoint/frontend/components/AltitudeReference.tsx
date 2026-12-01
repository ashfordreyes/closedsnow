import { useMemo } from "react";
import { beamPoint } from "../lib/beam";
import type { VolumeMetadata } from "../lib/api";

export default function AltitudeReference({ metadata, visibleSweeps, exaggeration }: {
  metadata: VolumeMetadata;
  visibleSweeps: Record<string, boolean>;
  exaggeration: number;
}) {
  const ticks = useMemo(() => {
    const heights = metadata.sweeps
      .filter((sweep) => visibleSweeps[sweep.id] !== false)
      .flatMap((sweep) => {
        const lastRangeM = sweep.range_start_m + sweep.range_step_m * (sweep.range_count - 1);
        return [
          beamPoint(sweep.range_start_m, sweep.elevation_deg).heightM,
          beamPoint(lastRangeM, sweep.elevation_deg).heightM,
        ];
      });
    if (!heights.length) return [];
    const minimum = Math.min(...heights);
    const maximum = Math.max(...heights);
    const floor = maximum === minimum ? 0 : minimum;
    return Array.from({ length: 5 }, (_, index) => maximum - ((maximum - floor) * index) / 4);
  }, [metadata.sweeps, visibleSweeps]);

  return (
    <aside className="altitude-reference" aria-label="Altitude AGL reference scale in meters">
      <div className="legend-heading"><span>Altitude AGL</span><span>m</span></div>
      {ticks.length ? (
        <div className="altitude-reference-body" aria-hidden="true">
          <div className="altitude-reference-scale">
            {ticks.map((value, index) => <i key={`${value}-${index}`} style={{ top: `${(index / (ticks.length - 1)) * 100}%` }} />)}
          </div>
          <div className="altitude-reference-values">
            {/* This scene ruler intentionally keeps meter precision independent of the unit toggle. */}
            {ticks.map((value, index) => <span key={`${value}-${index}`}>{Math.round(value).toLocaleString()} m</span>)}
          </div>
        </div>
      ) : <p className="altitude-reference-empty">No elevations shown</p>}
      <p className="altitude-reference-note">{exaggeration.toFixed(0)}× vertical exaggeration</p>
    </aside>
  );
}
