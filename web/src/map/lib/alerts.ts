export type AlertKind = "tornado-warning" | "severe-thunderstorm-warning" | "tornado-watch" | "severe-thunderstorm-watch";
export type AlertTier = "warning" | "watch";

export type AlertProperties = { kind: AlertKind; id: string | null; headline: string | null; expires: string | null };
export type AlertSourceState = "ok" | "partial" | "unavailable";
export type AlertCollection = GeoJSON.FeatureCollection<GeoJSON.Geometry, AlertProperties> & {
  sources?: Record<string, AlertSourceState>;
  updated_at?: string;
};

export const EMPTY_ALERTS: AlertCollection = { type: "FeatureCollection", features: [] };

/** The four hazard classes, in the order the legend lists them: most urgent first.
 *
 *  `color` duplicates the `--hazard-*` tokens in `globals.css` as literals because MapLibre
 *  paint properties cannot read CSS custom properties — the same constraint the station
 *  reference overlay carries (`RadarMap.tsx`). Change both together or the legend will
 *  disagree with the polygons it describes.
 *
 *  `tier` drives the solid/dashed distinction, so the layer stays readable without relying
 *  on color alone (docs/storm-watch-design.md §6).
 */
export const ALERT_KINDS: { kind: AlertKind; label: string; color: string; tier: AlertTier }[] = [
  { kind: "tornado-warning", label: "Tornado warning", color: "#E23B3B", tier: "warning" },
  { kind: "severe-thunderstorm-warning", label: "Severe thunderstorm warning", color: "#F0A32E", tier: "warning" },
  { kind: "tornado-watch", label: "Tornado watch", color: "#E8D44D", tier: "watch" },
  { kind: "severe-thunderstorm-watch", label: "Severe thunderstorm watch", color: "#3FBF8F", tier: "watch" },
];

const BY_KIND = new Map(ALERT_KINDS.map((entry) => [entry.kind, entry]));

export function alertLabel(kind: AlertKind): string {
  return BY_KIND.get(kind)?.label ?? "Alert";
}

export function alertSourcesMessage(sources?: Record<string, AlertSourceState>): string {
  return Object.entries(sources ?? {}).flatMap(([name, state]) => {
    if (state === "partial") return [`NWS ${name}: some zone geometry unresolved.`];
    if (state === "unavailable") return [`NWS ${name} feed unavailable; showing last copy.`];
    return [];
  }).join(" ");
}

/** A MapLibre `match` on `kind`, so both alert layers style from the one table above. */
export function alertMatch<T>(value: (entry: (typeof ALERT_KINDS)[number]) => T, fallback: T): unknown[] {
  return ["match", ["get", "kind"], ...ALERT_KINDS.flatMap((entry) => [entry.kind, value(entry)]), fallback];
}

/** How long a polygon has left, for the cursor tooltip. Alerts are short-lived and the
 *  remaining minutes are what a reader actually wants; an absolute timestamp would make
 *  them do the arithmetic. */
export function expiresIn(expires: string | null): string {
  if (!expires) return "—";
  const minutes = Math.round((new Date(expires).getTime() - Date.now()) / 60_000);
  if (Number.isNaN(minutes)) return "—";
  if (minutes <= 0) return "expiring";
  if (minutes < 60) return `${minutes} min left`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min left`;
}
