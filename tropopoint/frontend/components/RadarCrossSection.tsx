import { useMemo } from "react";
import { formatAltitude, formatDistance, type UnitSystem } from "../lib/units";
import type { CrossSectionMetadata } from "../lib/api";

/** Renders the backend's colored (height x range) raster with axis chrome around it: a
 *  height ruler on the left (top of frame = `height_top_m`, matching the panel recipe the
 *  3D altitude reference already uses) and a range ruler along the bottom, radar-centered
 *  at x=0 with the chosen bearing on the right and its reciprocal on the left — the same
 *  layout the reference RHI image uses. Elevation angle is conical, not a flat height, so
 *  it cannot be drawn as a horizontal gridline the way the height ruler can; the sweep
 *  count is surfaced as a caption instead. */
export default function RadarCrossSection({ metadata, imageUrl, unitSystem }: {
  metadata: CrossSectionMetadata;
  imageUrl: string;
  unitSystem: UnitSystem;
}) {
  const heightTicks = useMemo(
    () => Array.from({ length: 5 }, (_, index) => metadata.height_top_m - (metadata.height_top_m * index) / 4),
    [metadata.height_top_m],
  );
  const rangeTicks = useMemo(
    () => [-metadata.range_km, -metadata.range_km / 2, 0, metadata.range_km / 2, metadata.range_km],
    [metadata.range_km],
  );

  return (
    <div className="cross-section-frame" aria-label="Radar cross section">
      <div className="cross-section-height-axis" aria-hidden="true">
        {heightTicks.map((value, index) => (
          <span key={`${value}-${index}`} style={{ top: `${(index / (heightTicks.length - 1)) * 100}%` }}>{formatAltitude(value, unitSystem)}</span>
        ))}
      </div>
      <div className="cross-section-plot">
        {/* eslint-disable-next-line @next/next/no-img-element -- server-rendered raster, not a Next asset */}
        <img src={imageUrl} alt={`Vertical cross section of ${metadata.product.label} along ${Math.round(metadata.azimuth_deg)}° / ${Math.round(metadata.reciprocal_azimuth_deg)}°`} />
        <span className="cross-section-radar-mark" style={{ left: "50%" }} title="Radar position" />
      </div>
      <div className="cross-section-range-axis" aria-hidden="true">
        {rangeTicks.map((value, index) => (
          <span key={`${value}-${index}`} style={{ left: `${((value + metadata.range_km) / (metadata.range_km * 2)) * 100}%` }}>
            {value === 0 ? "Radar" : formatDistance(Math.abs(value) * 1000, unitSystem)}
          </span>
        ))}
      </div>
      <p className="cross-section-caption">
        {Math.round(metadata.reciprocal_azimuth_deg)}° <span aria-hidden="true">←</span> Radar <span aria-hidden="true">→</span> {Math.round(metadata.azimuth_deg)}°
        <span className="cross-section-caption-sweeps"> · {metadata.elevations_deg.length} elevation tilts</span>
      </p>
    </div>
  );
}
