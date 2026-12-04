import type { StyleSpecification } from "maplibre-gl";

export const ESRI_IMAGERY_TILES = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
export const ESRI_ROADS_TILES = "https://services.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}";
export const ESRI_DARK_GRAY_TILES = "https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}";
export const ESRI_DARK_GRAY_REF_TILES = "https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}";
export function modisDate() { const day = new Date(); day.setUTCDate(day.getUTCDate() - 1); return day.toISOString().slice(0, 10); }

/** The default ("standard") basemap: Esri World Dark Gray Canvas plus its reference labels
 *  (DESIGN.md §2). A dark, low-detail ground keeps the radar ramp and the dark chrome
 *  legible. The background matches `--bg-canvas` (MapLibre paint cannot read custom
 *  properties, so the literal changes with the token). Every layer here is a base-style
 *  layer that `applyBaseStyleVisibility` hides under the other basemaps. */
export function defaultBaseStyle(): StyleSpecification {
  const attribution = "Basemap: Esri, HERE, Garmin, © OpenStreetMap contributors";
  return {
    version: 8,
    sources: {
      "dark-gray": { type: "raster", tiles: [ESRI_DARK_GRAY_TILES], tileSize: 256, maxzoom: 16, attribution },
      "dark-gray-reference": { type: "raster", tiles: [ESRI_DARK_GRAY_REF_TILES], tileSize: 256, maxzoom: 16 },
    },
    layers: [
      { id: "background", type: "background", paint: { "background-color": "#1b1b1b" } },
      { id: "dark-gray", type: "raster", source: "dark-gray" },
      { id: "dark-gray-reference", type: "raster", source: "dark-gray-reference" },
    ],
  };
}
