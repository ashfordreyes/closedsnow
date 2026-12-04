import type { SnowSquallFrame } from "../lib/map-overlays";

type SnowSquallLegendProps = { frame?: SnowSquallFrame | null };

// SPC's own sector-19 fill: ascending snow-squall risk reads blue → cyan → purple → magenta,
// the same categories the raster tiles already carry — this just labels them.
const RAMP: { color: string; label: string }[] = [
  { color: "#3B6FE0", label: "Marginal" },
  { color: "#33C2C2", label: "Slight" },
  { color: "#8B4FD6", label: "Elevated" },
  { color: "#D63BB0", label: "Significant" },
];

function utcTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  }).format(date)} UTC`;
}

export default function SnowSquallLegend({ frame }: SnowSquallLegendProps) {
  if (!frame) return null;
  return (
    <aside className="reflectivity-legend" aria-label="SPC snow squall parameter">
      <div className="legend-heading"><span>SPC snow squall parameter</span><span>SNSQ</span></div>
      <div className="legend-scale" style={{ gridTemplateColumns: `repeat(${RAMP.length}, 1fr)` }} aria-hidden="true">
        {RAMP.map((step) => <i key={step.label} style={{ background: step.color }} />)}
      </div>
      <div className="legend-values" style={{ gridTemplateColumns: `repeat(${RAMP.length}, 1fr)` }} aria-hidden="true">
        {RAMP.map((step) => <span key={step.label}>{step.label}</span>)}
      </div>
      <p className="data-note">{frame.provider ?? "NOAA SPC"} · {utcTime(frame.observed_at)}</p>
    </aside>
  );
}
