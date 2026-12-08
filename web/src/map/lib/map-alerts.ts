import type { GeoJSONSource, Map as MapLibreMap } from "maplibre-gl";
import { alertMatch, type AlertCollection, type AlertKind, type AlertTier } from "./alerts";
import {
  ALERT_WARNING_FILL_LAYER,
  ALERT_WARNING_LAYERS,
  ALERT_WARNING_OUTLINE_LAYER,
  ALERT_WATCH_FILL_LAYER,
  ALERT_WATCH_LAYERS,
  ALERT_WATCH_OUTLINE_LAYER,
  enforceOverlayOrder,
} from "./map-overlays";

export const ALERT_SOURCE = "alerts";
export const ALERT_LAYERS = [...ALERT_WATCH_LAYERS, ...ALERT_WARNING_LAYERS] as const;

export type AlertVisibility = { warnings: boolean; watches: boolean };

const WATCH_KINDS: AlertKind[] = ["tornado-watch", "severe-thunderstorm-watch"];
const WARNING_KINDS: AlertKind[] = ["tornado-warning", "severe-thunderstorm-warning"];

function tierFilter(kinds: AlertKind[]) {
  return ["in", ["get", "kind"], ["literal", kinds]] as never;
}

function layerVisibility(visible: boolean): "visible" | "none" {
  return visible ? "visible" : "none";
}

function addTierLayers(
  instance: MapLibreMap,
  fillId: string,
  outlineId: string,
  kinds: AlertKind[],
  tier: AlertTier,
  visible: boolean,
): void {
  const layout = { visibility: layerVisibility(visible) };
  const filter = tierFilter(kinds);
  if (!instance.getLayer(fillId)) {
    instance.addLayer({
      id: fillId,
      type: "fill",
      source: ALERT_SOURCE,
      filter,
      layout,
      paint: {
        "fill-color": alertMatch((entry) => entry.color, "#E23B3B") as never,
        "fill-opacity": tier === "warning" ? 0.16 : 0.1,
      },
    });
  }
  if (!instance.getLayer(outlineId)) {
    instance.addLayer({
      id: outlineId,
      type: "line",
      source: ALERT_SOURCE,
      filter,
      layout,
      paint: {
        "line-color": alertMatch((entry) => entry.color, "#E23B3B") as never,
        "line-width": tier === "warning" ? 2 : 1.5,
        "line-dasharray": tier === "warning" ? [1] : [2, 1.5],
      },
    });
  }
}

/** Install the normalized alert source with independently controllable watch and warning groups. */
export function addAlertLayers(
  instance: MapLibreMap,
  data: AlertCollection,
  visible: AlertVisibility = { warnings: true, watches: true },
): void {
  const source = instance.getSource(ALERT_SOURCE) as GeoJSONSource | undefined;
  if (source) source.setData(data);
  else instance.addSource(ALERT_SOURCE, { type: "geojson", data, attribution: "Alerts: NOAA NWS" });

  addTierLayers(instance, ALERT_WATCH_FILL_LAYER, ALERT_WATCH_OUTLINE_LAYER, WATCH_KINDS, "watch", visible.watches);
  addTierLayers(instance, ALERT_WARNING_FILL_LAYER, ALERT_WARNING_OUTLINE_LAYER, WARNING_KINDS, "warning", visible.warnings);
  setAlertVisibility(instance, visible);
  enforceOverlayOrder(instance);
}

export function setAlertVisibility(instance: MapLibreMap, visible: AlertVisibility): void {
  for (const id of ALERT_WATCH_LAYERS) {
    if (instance.getLayer(id)) instance.setLayoutProperty(id, "visibility", layerVisibility(visible.watches));
  }
  for (const id of ALERT_WARNING_LAYERS) {
    if (instance.getLayer(id)) instance.setLayoutProperty(id, "visibility", layerVisibility(visible.warnings));
  }
}

export function visibleAlertLayers(instance: MapLibreMap, visible: AlertVisibility): string[] {
  return [
    ...(visible.watches ? ALERT_WATCH_LAYERS : []),
    ...(visible.warnings ? ALERT_WARNING_LAYERS : []),
  ].filter((id) => Boolean(instance.getLayer(id)));
}

/** Insert below alert/station layers; the advanced ordering helper then places all overlays. */
export function alertOverlayAnchor(instance: MapLibreMap): string | undefined {
  if (instance.getLayer(ALERT_WATCH_FILL_LAYER)) return ALERT_WATCH_FILL_LAYER;
  if (instance.getLayer(ALERT_WARNING_FILL_LAYER)) return ALERT_WARNING_FILL_LAYER;
  return instance.getLayer("stations") ? "stations" : undefined;
}
