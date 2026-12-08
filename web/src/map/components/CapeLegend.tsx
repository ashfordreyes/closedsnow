import { dataNote, legendHeading, legendPanel } from "../../ui";
import type { CapeFrame } from "../lib/map-overlays";

type CapeLegendProps = { frame?: CapeFrame | null };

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

export default function CapeLegend({ frame }: CapeLegendProps) {
  if (!frame) return null;
  return (
    <aside className={legendPanel} aria-label="SPC MLCAPE">
      <div className={legendHeading}><span>SPC MLCAPE</span><span>J/kg</span></div>
      <p className={dataNote}>{frame.provider ?? "NOAA SPC"} · {utcTime(frame.observed_at)}</p>
    </aside>
  );
}
