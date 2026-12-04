import type { MesoscaleDiscussionCollection } from "../lib/map-overlays";

type MesoscaleDiscussionLegendProps = { collection?: MesoscaleDiscussionCollection | null };

/** List each active SPC Mesoscale Discussion, mirroring `OutlookLegend`'s shape. */
export default function MesoscaleDiscussionLegend({ collection }: MesoscaleDiscussionLegendProps) {
  const features = collection?.features ?? [];
  if (features.length === 0) return null;

  return (
    <aside className="alert-legend" aria-label="SPC mesoscale discussions">
      <div className="alert-legend-heading">SPC mesoscale discussions</div>
      <ul>
        {features.map((feature) => (
          <li key={feature.properties.number} style={{ color: "#B084F5" }}>
            <i aria-hidden="true" style={{ backgroundColor: "#B084F5", border: "1px solid #B084F5", height: "0.75rem" }} />
            <span style={{ color: "var(--text-secondary)" }}>{feature.properties.concerning ?? "Mesoscale discussion"}</span>
            <b>MD {feature.properties.number}</b>
          </li>
        ))}
      </ul>
    </aside>
  );
}
