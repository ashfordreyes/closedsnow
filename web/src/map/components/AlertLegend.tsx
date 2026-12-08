import { legendCount, legendHeading, legendList, legendPanel, legendRow } from "../../ui";
import { ALERT_KINDS, type AlertCollection, type AlertKind, type AlertTier } from "../lib/alerts";

const ALL_TIERS: readonly AlertTier[] = ["warning", "watch"];

/** Names the four hazard classes the overlay draws, and how many of each are active.
 *
 *  A child of the bottom-right overlay rail rather than a second element pinned to that
 *  corner (docs/storm-watch-design.md §4 rule 3), so it stacks with the product legend instead of colliding
 *  with it. Counts come from the same collection the polygons are drawn from, so the legend
 *  can never claim a class the map is not showing.
 */
export default function AlertLegend({ alerts, visibleTiers = ALL_TIERS }: {
  alerts: AlertCollection;
  visibleTiers?: readonly AlertTier[];
}) {
  const visible = new Set(visibleTiers);
  const identifiers = new Map<AlertKind, Set<string>>();
  for (const [index, feature] of alerts.features.entries()) {
    const kind = feature.properties.kind;
    const definition = ALERT_KINDS.find((entry) => entry.kind === kind);
    if (!definition || !visible.has(definition.tier)) continue;
    const ids = identifiers.get(kind) ?? new Set<string>();
    // A watch is represented by many affected-zone features. Its shared alert id keeps the
    // legend count at one; an upstream feature without an id still counts independently.
    ids.add(feature.properties.id ?? `feature-${index}`);
    identifiers.set(kind, ids);
  }
  if (identifiers.size === 0) return null;
  return (
    <aside className={legendPanel} aria-label="Active NWS warnings and watches">
      <div className={legendHeading}>NWS warnings and watches</div>
      <ul className={legendList}>
        {ALERT_KINDS.filter((entry) => identifiers.has(entry.kind)).map((entry) => (
          <li key={entry.kind} className={legendRow} style={{ color: entry.color }}>
            {/* Warnings read as a solid rule, watches as a dashed one: not color alone (docs/storm-watch-design.md §6). */}
            <i aria-hidden="true" className={`block border-t-2 border-current ${entry.tier === "watch" ? "border-dashed" : ""}`} />
            <span className="text-storm-text-secondary">{entry.label}</span>
            <b className={legendCount}>{identifiers.get(entry.kind)?.size}</b>
          </li>
        ))}
      </ul>
    </aside>
  );
}
