import { legendCount, legendHeading, legendList, legendPanel, legendRow } from "../../ui";
import type { Day1Outlook } from "../lib/map-overlays";

type OutlookLegendProps = { outlook?: Day1Outlook | null };

/** List only the categorical risks actually present in the active SPC outlook. */
export default function OutlookLegend({ outlook }: OutlookLegendProps) {
  const categories = new Map<string, Day1Outlook["features"][number]["properties"]>();
  for (const feature of outlook?.features ?? []) {
    const entry = feature.properties;
    if (entry.category && !categories.has(entry.category)) categories.set(entry.category, entry);
  }
  if (categories.size === 0) return null;

  return (
    <aside className={legendPanel} aria-label="SPC Day 1 convective outlook">
      <div className={legendHeading}>SPC Day 1 convective outlook</div>
      <ul className={legendList}>
        {[...categories.values()].map((entry) => (
          <li key={entry.category} className={legendRow} style={{ color: entry.stroke }}>
            <i
              aria-hidden="true"
              style={{ backgroundColor: entry.fill, border: `1px solid ${entry.stroke}`, height: "0.75rem" }}
            />
            <span className="text-storm-text-secondary">{entry.label}</span>
            <b className={legendCount}>{entry.category}</b>
          </li>
        ))}
      </ul>
    </aside>
  );
}
