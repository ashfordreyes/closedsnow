import type { GeoJSONSource, Map as MapLibreMap } from "maplibre-gl";
import { api } from "./api";

export type Day1OutlookProperties = {
  category: string;
  label: string;
  fill: string;
  stroke: string;
};

export type Day1Outlook = GeoJSON.FeatureCollection<
  GeoJSON.Polygon | GeoJSON.MultiPolygon,
  Day1OutlookProperties
> & {
  provider?: string;
  status?: "ok" | "stale";
  issued_at?: string;
  valid_at?: string;
  expires_at?: string;
};

export type CapeFrame = {
  frame: string;
  observed_at: string;
  bounds: [number, number, number, number];
  tile_template: string;
  max_zoom?: number;
  provider?: string;
  status?: "ok" | "stale";
};

export type SnowSquallFrame = {
  frame: string;
  observed_at: string;
  bounds: [number, number, number, number];
  tile_template: string;
  max_zoom?: number;
  provider?: string;
  status?: "ok" | "stale";
};

export type MesoscaleDiscussionProperties = {
  number: string;
  issued?: string;
  areas?: string;
  concerning?: string;
  valid?: string;
  url?: string;
};

export type MesoscaleDiscussionCollection = GeoJSON.FeatureCollection<
  GeoJSON.Polygon,
  MesoscaleDiscussionProperties
> & {
  provider?: string;
  status?: "ok" | "stale";
};

export const STATE_LINES_SOURCE = "state-lines";
export const STATE_LINES_LAYER = "state-lines";
export const STATE_LINE_LAYERS = [STATE_LINES_LAYER] as const;

export const DAY1_OUTLOOK_SOURCE = "day1-outlook";
export const DAY1_OUTLOOK_FILL_LAYER = "day1-outlook-fill";
export const DAY1_OUTLOOK_OUTLINE_LAYER = "day1-outlook-outline";
export const OUTLOOK_LAYERS = [DAY1_OUTLOOK_FILL_LAYER, DAY1_OUTLOOK_OUTLINE_LAYER] as const;

export const CAPE_LAYER_PREFIX = "cape-";
export const SNSQ_LAYER_PREFIX = "snsq-";

export const MESOSCALE_DISCUSSION_SOURCE = "mesoscale-discussions";
export const MESOSCALE_DISCUSSION_FILL_LAYER = "mesoscale-discussions-fill";
export const MESOSCALE_DISCUSSION_OUTLINE_LAYER = "mesoscale-discussions-outline";
export const MESOSCALE_DISCUSSION_LAYERS = [MESOSCALE_DISCUSSION_FILL_LAYER, MESOSCALE_DISCUSSION_OUTLINE_LAYER] as const;

// These are exported here so alert installation and overlay ordering share one vocabulary.
export const ALERT_WATCH_FILL_LAYER = "alerts-watch-fill";
export const ALERT_WATCH_OUTLINE_LAYER = "alerts-watch-outline";
export const ALERT_WATCH_LAYERS = [ALERT_WATCH_FILL_LAYER, ALERT_WATCH_OUTLINE_LAYER] as const;
export const ALERT_WARNING_FILL_LAYER = "alerts-warning-fill";
export const ALERT_WARNING_OUTLINE_LAYER = "alerts-warning-outline";
export const ALERT_WARNING_LAYERS = [ALERT_WARNING_FILL_LAYER, ALERT_WARNING_OUTLINE_LAYER] as const;

type LayerGroup = readonly string[];

function visibility(visible: boolean): "visible" | "none" {
  return visible ? "visible" : "none";
}

/** Set a group without assuming every layer has been installed yet. */
export function setLayerGroupVisibility(instance: MapLibreMap, layers: LayerGroup, visible: boolean): void {
  for (const id of layers) {
    if (instance.getLayer(id)) instance.setLayoutProperty(id, "visibility", visibility(visible));
  }
}

export function setStateLinesVisible(instance: MapLibreMap, visible: boolean): void {
  setLayerGroupVisibility(instance, STATE_LINE_LAYERS, visible);
}

export function setOutlookVisible(instance: MapLibreMap, visible: boolean): void {
  setLayerGroupVisibility(instance, OUTLOOK_LAYERS, visible);
}

export function setMesoscaleDiscussionVisible(instance: MapLibreMap, visible: boolean): void {
  setLayerGroupVisibility(instance, MESOSCALE_DISCUSSION_LAYERS, visible);
}

export function capeLayerId(frame: Pick<CapeFrame, "frame">): string {
  return `${CAPE_LAYER_PREFIX}${frame.frame}`;
}

export function capeLayerIds(instance: MapLibreMap): string[] {
  return instance.getStyle().layers
    .map((layer) => layer.id)
    .filter((id) => id.startsWith(CAPE_LAYER_PREFIX));
}

export function setCapeVisible(instance: MapLibreMap, visible: boolean): void {
  setLayerGroupVisibility(instance, capeLayerIds(instance), visible);
}

export function snowSquallLayerId(frame: Pick<SnowSquallFrame, "frame">): string {
  return `${SNSQ_LAYER_PREFIX}${frame.frame}`;
}

export function snowSquallLayerIds(instance: MapLibreMap): string[] {
  return instance.getStyle().layers
    .map((layer) => layer.id)
    .filter((id) => id.startsWith(SNSQ_LAYER_PREFIX));
}

export function setSnowSquallVisible(instance: MapLibreMap, visible: boolean): void {
  setLayerGroupVisibility(instance, snowSquallLayerIds(instance), visible);
}

/** Install or refresh the local state-boundary overlay. */
export function addStateLineLayer(
  instance: MapLibreMap,
  data: GeoJSON.FeatureCollection,
  visible = true,
): void {
  const source = instance.getSource(STATE_LINES_SOURCE) as GeoJSONSource | undefined;
  if (source) {
    source.setData(data);
  } else {
    instance.addSource(STATE_LINES_SOURCE, { type: "geojson", data });
  }

  if (!instance.getLayer(STATE_LINES_LAYER)) {
    instance.addLayer({
      id: STATE_LINES_LAYER,
      type: "line",
      source: STATE_LINES_SOURCE,
      layout: { visibility: visibility(visible) },
      paint: {
        "line-color": "#526B7A",
        "line-opacity": 0.9,
        "line-width": ["interpolate", ["linear"], ["zoom"], 3, 0.7, 8, 1.25],
      },
    });
  } else {
    setStateLinesVisible(instance, visible);
  }
  enforceOverlayOrder(instance);
}

/** Install or refresh the normalized SPC Day 1 categorical outlook. */
export function addOutlookLayers(instance: MapLibreMap, data: Day1Outlook, visible = true): void {
  const source = instance.getSource(DAY1_OUTLOOK_SOURCE) as GeoJSONSource | undefined;
  if (source) {
    source.setData(data);
  } else {
    instance.addSource(DAY1_OUTLOOK_SOURCE, { type: "geojson", data, attribution: "Outlook: NOAA SPC" });
  }

  const layout = { visibility: visibility(visible) };
  if (!instance.getLayer(DAY1_OUTLOOK_FILL_LAYER)) {
    instance.addLayer({
      id: DAY1_OUTLOOK_FILL_LAYER,
      type: "fill",
      source: DAY1_OUTLOOK_SOURCE,
      layout,
      paint: {
        "fill-color": ["coalesce", ["get", "fill"], "#C1E9C1"],
        "fill-opacity": 0.2,
      },
    });
  }
  if (!instance.getLayer(DAY1_OUTLOOK_OUTLINE_LAYER)) {
    instance.addLayer({
      id: DAY1_OUTLOOK_OUTLINE_LAYER,
      type: "line",
      source: DAY1_OUTLOOK_SOURCE,
      layout,
      paint: {
        "line-color": ["coalesce", ["get", "stroke"], "#55BB55"],
        "line-opacity": 0.9,
        "line-width": ["interpolate", ["linear"], ["zoom"], 3, 1, 8, 1.75],
      },
    });
  }
  setOutlookVisible(instance, visible);
  enforceOverlayOrder(instance);
}

/** Install or refresh the normalized SPC Active Mesoscale Discussion collection. */
export function addMesoscaleDiscussionLayers(instance: MapLibreMap, data: MesoscaleDiscussionCollection, visible = true): void {
  const source = instance.getSource(MESOSCALE_DISCUSSION_SOURCE) as GeoJSONSource | undefined;
  if (source) {
    source.setData(data);
  } else {
    instance.addSource(MESOSCALE_DISCUSSION_SOURCE, { type: "geojson", data, attribution: "Discussions: NOAA SPC" });
  }

  const layout = { visibility: visibility(visible) };
  if (!instance.getLayer(MESOSCALE_DISCUSSION_FILL_LAYER)) {
    instance.addLayer({
      id: MESOSCALE_DISCUSSION_FILL_LAYER,
      type: "fill",
      source: MESOSCALE_DISCUSSION_SOURCE,
      layout,
      paint: { "fill-color": "#B084F5", "fill-opacity": 0.15 },
    });
  }
  if (!instance.getLayer(MESOSCALE_DISCUSSION_OUTLINE_LAYER)) {
    instance.addLayer({
      id: MESOSCALE_DISCUSSION_OUTLINE_LAYER,
      type: "line",
      source: MESOSCALE_DISCUSSION_SOURCE,
      layout,
      paint: {
        "line-color": "#B084F5",
        "line-dasharray": [2, 1],
        "line-opacity": 0.9,
        "line-width": ["interpolate", ["linear"], ["zoom"], 3, 1, 8, 1.75],
      },
    });
  }
  setMesoscaleDiscussionVisible(instance, visible);
  enforceOverlayOrder(instance);
}

/** Remove frame-scoped CAPE sources after their replacement is safely installed. */
export function removeCapeLayers(instance: MapLibreMap, exceptId?: string): void {
  for (const id of capeLayerIds(instance)) {
    if (id === exceptId) continue;
    if (instance.getLayer(id)) instance.removeLayer(id);
    if (instance.getSource(id)) instance.removeSource(id);
  }
}

/** Paint one immutable CAPE frame through the same `/api/radar` proxy as radar tiles. */
export function showCapeFrame(instance: MapLibreMap, frame: CapeFrame, visible = true): string {
  const id = capeLayerId(frame);
  if (!instance.getSource(id)) {
    instance.addSource(id, {
      type: "raster",
      tiles: [`${api}${frame.tile_template}`],
      tileSize: 256,
      bounds: frame.bounds,
      maxzoom: frame.max_zoom ?? 12,
      attribution: `CAPE: ${frame.provider ?? "NOAA Storm Prediction Center"}`,
    });
  }
  if (!instance.getLayer(id)) {
    instance.addLayer({
      id,
      type: "raster",
      source: id,
      layout: { visibility: visibility(visible) },
      paint: { "raster-opacity": 0.6, "raster-resampling": "nearest" },
    });
  } else {
    setLayerGroupVisibility(instance, [id], visible);
  }

  removeCapeLayers(instance, id);
  enforceOverlayOrder(instance);
  return id;
}

/** Remove frame-scoped Snow Squall Parameter sources after their replacement is installed. */
export function removeSnowSquallLayers(instance: MapLibreMap, exceptId?: string): void {
  for (const id of snowSquallLayerIds(instance)) {
    if (id === exceptId) continue;
    if (instance.getLayer(id)) instance.removeLayer(id);
    if (instance.getSource(id)) instance.removeSource(id);
  }
}

/** Paint one immutable Snow Squall Parameter frame, mirroring `showCapeFrame`. */
export function showSnowSquallFrame(instance: MapLibreMap, frame: SnowSquallFrame, visible = true): string {
  const id = snowSquallLayerId(frame);
  if (!instance.getSource(id)) {
    instance.addSource(id, {
      type: "raster",
      tiles: [`${api}${frame.tile_template}`],
      tileSize: 256,
      bounds: frame.bounds,
      maxzoom: frame.max_zoom ?? 12,
      attribution: `Snow squall parameter: ${frame.provider ?? "NOAA Storm Prediction Center"}`,
    });
  }
  if (!instance.getLayer(id)) {
    instance.addLayer({
      id,
      type: "raster",
      source: id,
      layout: { visibility: visibility(visible) },
      paint: { "raster-opacity": 0.6, "raster-resampling": "nearest" },
    });
  } else {
    setLayerGroupVisibility(instance, [id], visible);
  }

  removeSnowSquallLayers(instance, id);
  enforceOverlayOrder(instance);
  return id;
}

/**
 * Reassert the advanced-map overlay invariant after any asynchronous source is installed.
 * Moving existing layers bottom-to-top leaves basemap layers below this entire stack.
 */
export function enforceOverlayOrder(instance: MapLibreMap): void {
  const styleLayers = instance.getStyle().layers;
  const cape = styleLayers.map((layer) => layer.id).filter((id) => id.startsWith(CAPE_LAYER_PREFIX));
  const snowSquall = styleLayers.map((layer) => layer.id).filter((id) => id.startsWith(SNSQ_LAYER_PREFIX));
  const composite = styleLayers.map((layer) => layer.id).filter((id) => id.startsWith("composite-"));
  const radar = styleLayers.map((layer) => layer.id).filter((id) => id.startsWith("radar-"));
  const ordered = [
    ...cape,
    ...snowSquall,
    ...OUTLOOK_LAYERS,
    ...MESOSCALE_DISCUSSION_LAYERS,
    // The national mosaic sits under single-site Level II so a loaded site always reads on top.
    ...composite,
    ...radar,
    STATE_LINES_LAYER,
    "station-reference",
    ...ALERT_WATCH_LAYERS,
    ...ALERT_WARNING_LAYERS,
    "stations",
  ];
  for (const id of ordered) {
    if (instance.getLayer(id)) instance.moveLayer(id);
  }
}
