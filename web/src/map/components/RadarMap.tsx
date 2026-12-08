
import { useEffect, useImperativeHandle, useRef, useState, type ReactNode, type Ref } from "react";
import * as maplibregl from "maplibre-gl";
import type { Map as MapLibreMap } from "maplibre-gl";
import AlertLegend from "./AlertLegend";
import BasemapPicker, { BASEMAP_LABELS, type Basemap } from "./BasemapPicker";
import CapeLegend from "./CapeLegend";
import ControlPanel from "./ControlPanel";
import { ICONS } from "./Icon";
import FeatureProgress, { type FeatureProgressState } from "./FeatureProgress";
import Masthead from "./Masthead";
import MesoscaleDiscussionLegend from "./MesoscaleDiscussionLegend";
import OutlookLegend from "./OutlookLegend";
import ProductLegend from "./ProductLegend";
import ProductPicker, { type ProductToggle } from "./ProductPicker";
import SnowSquallLegend from "./SnowSquallLegend";
import StationCombobox from "./StationCombobox";
import StatusMessage from "./StatusMessage";
import { EMPTY_ALERTS, alertLabel, alertSourcesMessage, expiresIn, type AlertCollection, type AlertKind, type AlertTier } from "../lib/alerts";
import { addAlertLayers, alertOverlayAnchor, visibleAlertLayers } from "../lib/map-alerts";
import { api, responseError, sweepBounds, sweepLabel, tileTemplate, type Frame, type ProductInfo, type Station, type Sweep } from "../lib/api";
import { ESRI_IMAGERY_TILES, ESRI_ROADS_TILES, defaultBaseStyle, viirsDate, viirsTiles } from "../lib/basemaps";
import { RESORTS, RESORT_VIEW, nearestStation } from "../lib/resorts";
import type { MapAction } from "../../chat/contract";
import { btnOutline, field, panelLabel, panelValue } from "../../ui";
import { beamHeightM, destinationPoint, groundRangeAndBearing } from "../lib/beam";
import { goesSectorForView, type GoesFrame, type GoesSector } from "../lib/goes";
import {
  addMesoscaleDiscussionLayers,
  addOutlookLayers,
  addStateLineLayer,
  CAPE_LAYER_PREFIX,
  enforceOverlayOrder,
  setCapeVisible,
  setMesoscaleDiscussionVisible,
  setOutlookVisible,
  setSnowSquallVisible,
  setStateLinesVisible,
  showCapeFrame,
  showSnowSquallFrame,
  SNSQ_LAYER_PREFIX,
  type CapeFrame,
  type Day1Outlook,
  type MesoscaleDiscussionCollection,
  type SnowSquallFrame,
} from "../lib/map-overlays";
import { ALERTS_CADENCE_S, COMPOSITE_CADENCE_S, RADAR_CADENCE_S, SPC_RASTER_CADENCE_S, useReportDataAge } from "../lib/data-age";
import { readLowPower, useLowPower } from "../lib/low-power";
import { usePageTitle } from "../lib/page-title";
import { publishSelection, readSelectionParams } from "../lib/selection";
import { formatAltitude, formatDistance, useUnits, type UnitSystem } from "../lib/units";

type Beam = { rangeM: number; bearingDeg: number; beamAglM: number; beamMslM: number | null };
type Composite = { frame: string; observed_at: string; bounds: [number, number, number, number]; tile_template: string; product: ProductInfo };
type Tooltip = { x: number; y: number; beam: Beam | null; alerts: { kind: AlertKind; id: string | null; expires: string | null }[] };

const style = import.meta.env.VITE_MAP_STYLE || defaultBaseStyle();

// The outermost ring is also how far the azimuth spokes run.
const REFERENCE_RING_RANGES_M = [50_000, 100_000, 150_000, 200_000];
const REFERENCE_SPOKE_STEP_DEG = 30;

// Matches the backend's own cache TTL, so a poll can never cost an upstream round trip that
// would only return the document already in hand.
const ALERT_POLL_MS = 60_000;
const OUTLOOK_POLL_MS = 120_000;
const CAPE_POLL_MS = 300_000;
const MESOSCALE_DISCUSSION_POLL_MS = 120_000;
const SNSQ_POLL_MS = 300_000;
const COMPOSITE_POLL_MS = 120_000;
const COMPOSITE_LABEL = "MRMS composite reflectivity";
const SCAN_TIME = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZone: "UTC" });

/** Range rings and azimuth spokes around a station, as GeoJSON.
 *
 *  Derived entirely from the station's own coordinates, which the catalog already holds,
 *  so this can be drawn the instant a site is picked — before any radar request has been
 *  answered — and gives immediate confirmation that the selection registered.
 */
function referenceGeometry(station: Station): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = REFERENCE_RING_RANGES_M.map((rangeM) => ({
    type: "Feature",
    properties: { rangeM },
    geometry: {
      type: "LineString",
      // 2° steps: a 200 km ring is ~1250 km around, so this stays under 4 km per segment
      // and reads as a smooth circle at every zoom the radar layer is visible at.
      coordinates: Array.from({ length: 181 }, (_, step) => {
        const { lat, lon } = destinationPoint(station.latitude, station.longitude, rangeM, step * 2);
        return [lon, lat];
      }),
    },
  }));
  const outer = REFERENCE_RING_RANGES_M[REFERENCE_RING_RANGES_M.length - 1];
  for (let bearing = 0; bearing < 360; bearing += REFERENCE_SPOKE_STEP_DEG) {
    const end = destinationPoint(station.latitude, station.longitude, outer, bearing);
    features.push({
      type: "Feature",
      properties: { bearing },
      geometry: { type: "LineString", coordinates: [[station.longitude, station.latitude], [end.lon, end.lat]] },
    });
  }
  return { type: "FeatureCollection", features };
}

/** Draw (or move) the reference overlay, returning the label markers to keep.
 *
 *  Labels are DOM markers rather than a symbol layer on purpose: the raster basemaps carry
 *  no `glyphs` endpoint, so a symbol layer would silently render nothing.
 */
function drawStationReference(instance: MapLibreMap, station: Station, units: UnitSystem, previous: maplibregl.Marker[]): maplibregl.Marker[] {
  const data = referenceGeometry(station);
  const source = instance.getSource("station-reference") as maplibregl.GeoJSONSource | undefined;
  if (source) {
    source.setData(data);
  } else {
    instance.addSource("station-reference", { type: "geojson", data });
    instance.addLayer(
      {
        id: "station-reference", type: "line", source: "station-reference",
        paint: { "line-color": "#58B4FF", "line-width": 1, "line-opacity": 0.35 },
      },
      alertOverlayAnchor(instance),
    );
  }
  enforceOverlayOrder(instance);
  for (const marker of previous) marker.remove();
  return REFERENCE_RING_RANGES_M.map((rangeM) => {
    const element = document.createElement("span");
    element.className = "storm-ring-label";
    element.textContent = formatDistance(rangeM, units);
    // Due north, where the label sits clear of the readout panel on the left.
    const { lat, lon } = destinationPoint(station.latitude, station.longitude, rangeM, 0);
    return new maplibregl.Marker({ element }).setLngLat([lon, lat]).addTo(instance);
  });
}

/** Where to load a product a sweep doesn't carry: the split-cut twin at the same
 *  elevation if one exists, else the lowest-elevation sweep that carries it at all. */
function sweepForProduct(frame: Frame, currentSweepId: string, productId: string): Sweep {
  const current = frame.sweeps.find((item) => item.id === currentSweepId) ?? frame.sweeps[0];
  if (current.products.includes(productId)) return current;
  const sameElevation = frame.sweeps.find((item) => item.elevation_deg === current.elevation_deg && item.products.includes(productId));
  if (sameElevation) return sameElevation;
  const candidates = frame.sweeps.filter((item) => item.products.includes(productId));
  return candidates.reduce((best, item) => (item.elevation_deg < best.elevation_deg ? item : best), candidates[0]) ?? current;
}

/** What the page can ask of the map; the guide's map tools end up here (ADR-0046). */
export type MapHandle = { apply: (action: MapAction) => void };

export default function RadarMap({ headerExtra, ref }: { headerExtra?: ReactNode; ref?: Ref<MapHandle> }) {
  const mapElement = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  // A monotonic ticket so a slow earlier response can never overwrite a newer selection.
  const ticket = useRef(0);
  const inFlight = useRef<AbortController | null>(null);
  const load = useRef<(station: Station, sweep?: string, product?: string, recenter?: boolean, keepComposite?: boolean) => void>(() => {});
  const baseLayerIds = useRef<string[]>([]);
  const referenceMarkers = useRef<maplibregl.Marker[]>([]);
  const stationMarkers = useRef<maplibregl.Marker[]>([]);
  const resortMarkers = useRef<maplibregl.Marker[]>([]);
  // A monotonic ticket for GOES loads, mirroring `ticket` above but kept separate since a
  // basemap switch and a station switch are independent races.
  const goesTicket = useRef(0);
  // The sector currently shown, so the view listener below only reloads on an actual
  // sector change rather than on every pan/zoom inside the same sector.
  const goesSector = useRef<GoesSector | null>(null);
  // Read by the map's one-shot `moveend` listener, which cannot close over the `basemap`
  // state set after it was registered.
  const basemapRef = useRef<Basemap>("standard");
  // Separate from `loadingFrame`: the JSON answering says nothing about whether any pixels
  // have arrived, and the tile wait is the one the user actually sees.
  const tileTicket = useRef(0);
  // Read by the one-shot `load` handler, which cannot close over state/data that arrives later.
  const overlayState = useRef({
    alerts: EMPTY_ALERTS as AlertCollection,
    showWarnings: true,
    showWatches: true,
    stateLines: null as GeoJSON.FeatureCollection | null,
    showStateLines: false,
    outlook: null as Day1Outlook | null,
    showOutlook: false,
    cape: null as CapeFrame | null,
    showCape: false,
    snowSquall: null as SnowSquallFrame | null,
    showSnowSquall: false,
    mesoscaleDiscussion: null as MesoscaleDiscussionCollection | null,
    showMesoscaleDiscussion: false,
    composite: null as Composite | null,
    showComposite: true,
  });

  const [units] = useUnits();
  const [stations, setStations] = useState<Station[]>([]);
  const [station, setStation] = useState<Station | null>(null);
  const [frame, setFrame] = useState<Frame | null>(null);
  const [loadingFrame, setLoadingFrame] = useState(false);
  const [error, setError] = useState("");
  const [basemap, setBasemap] = useState<Basemap>("standard");
  const [goesFrame, setGoesFrame] = useState<GoesFrame | null>(null);
  const [opacity, setOpacity] = useState(1);
  const [tooltip, setTooltip] = useState<Tooltip | null>(null);
  const [tilesPending, setTilesPending] = useState(false);
  const [alerts, setAlerts] = useState<AlertCollection>(EMPTY_ALERTS);
  const [showWarnings, setShowWarnings] = useState(true);
  const [showWatches, setShowWatches] = useState(true);
  const [alertsError, setAlertsError] = useState("");
  const [stateLines, setStateLines] = useState<GeoJSON.FeatureCollection | null>(null);
  const [showStateLines, setShowStateLines] = useState(false);
  const [stateLinesError, setStateLinesError] = useState("");
  const [outlook, setOutlook] = useState<Day1Outlook | null>(null);
  const [showOutlook, setShowOutlook] = useState(false);
  const [outlookError, setOutlookError] = useState("");
  const [cape, setCape] = useState<CapeFrame | null>(null);
  const [showCape, setShowCape] = useState(false);
  const [capeError, setCapeError] = useState("");
  const [snowSquall, setSnowSquall] = useState<SnowSquallFrame | null>(null);
  const [showSnowSquall, setShowSnowSquall] = useState(false);
  const [snowSquallError, setSnowSquallError] = useState("");
  const [mesoscaleDiscussion, setMesoscaleDiscussion] = useState<MesoscaleDiscussionCollection | null>(null);
  const [showMesoscaleDiscussion, setShowMesoscaleDiscussion] = useState(false);
  const [mesoscaleDiscussionError, setMesoscaleDiscussionError] = useState("");
  // The MRMS national mosaic is the view before a site is chosen; picking a site turns it off
  // once (the user can turn it back on), so single-site Level II is not read through it.
  const [composite, setComposite] = useState<Composite | null>(null);
  const [showComposite, setShowComposite] = useState(true);
  const [compositeError, setCompositeError] = useState("");
  // Either /v1/stations or /v1/status failed: show one in-panel message; the basemap still renders.
  const [catalogFailed, setCatalogFailed] = useState(false);
  const [statusDown, setStatusDown] = useState(false);
  const [retryKey, setRetryKey] = useState(0);
  const loadCatalog = useRef<(instance: MapLibreMap) => Promise<void>>(async () => {});

  overlayState.current = {
    alerts,
    showWarnings,
    showWatches,
    stateLines,
    showStateLines,
    outlook,
    showOutlook,
    cape,
    showCape,
    snowSquall,
    showSnowSquall,
    mesoscaleDiscussion,
    showMesoscaleDiscussion,
    composite,
    showComposite,
  };
  const radarSteps = ["Fetch latest volume", "Render tiles"];
  const progress: FeatureProgressState | null = loadingFrame
    ? { label: "Loading Level II volume", steps: radarSteps, activeStep: 0 }
    : tilesPending ? { label: "Loading Level II volume", steps: radarSteps, activeStep: 1 }
      : null;

  /** Show the radar layer and hold the status line until the map stops fetching tiles. */
  function paintRadar(instance: MapLibreMap, next: Frame) {
    showRadar(instance, next, opacity);
    const mine = ++tileTicket.current;
    setTilesPending(true);
    instance.once("idle", () => { if (mine === tileTicket.current) setTilesPending(false); });
  }

  async function loadRadar(next: Station, sweep?: string, product?: string, recenter = true, keepComposite = false) {
    const mine = ++ticket.current;
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setLoadingFrame(true);
    setError("");
    // Everything derivable from the station catalog alone is committed before the await,
    // so picking a site moves the camera and paints its reference rings at once rather
    // than after a round trip that may involve an S3 download and a full volume decode.
    if (!station && !keepComposite) setShowComposite(false);
    setStation(next);
    // The frame in hand belongs to the outgoing station: its sweep list, elevations and
    // altitude would all misdescribe the new one, so drop it rather than show it during
    // the load. A refresh poll re-selects the same station and keeps its frame.
    if (station?.id !== next.id) setFrame(null);
    if (recenter) map.current?.flyTo({ center: [next.longitude, next.latitude], zoom: 7 });
    try {
      const query = new URLSearchParams();
      if (sweep) query.set("sweep", sweep);
      if (product) query.set("product", product);
      const suffix = query.toString();
      const response = await fetch(`${api}/v1/radars/${next.id}/latest${suffix ? `?${suffix}` : ""}`, { signal: controller.signal });
      if (!response.ok) throw new Error(await responseError(response, "Radar data is unavailable"));
      const loaded: Frame = await response.json();
      if (mine !== ticket.current) return;
      const instance = map.current;
      if (!instance) return;
      paintRadar(instance, loaded);
      setFrame(loaded);
    } catch (caught) {
      if (controller.signal.aborted || mine !== ticket.current) return;
      setError(caught instanceof Error ? caught.message : "Radar data is unavailable.");
    } finally {
      if (mine === ticket.current) setLoadingFrame(false);
    }
  }
  load.current = loadRadar;

  async function loadGoes(sector: GoesSector) {
    const mine = ++goesTicket.current;
    try {
      const response = await fetch(`${api}/v1/goes/${sector}/latest`);
      if (!response.ok) throw new Error(await responseError(response, "GOES imagery is unavailable"));
      const loaded: GoesFrame = await response.json();
      // The user may have switched basemaps or panned again while this was in flight.
      if (mine !== goesTicket.current) return;
      const instance = map.current;
      if (!instance || basemapRef.current !== "goes") return;
      goesSector.current = sector;
      showGoes(instance, loaded, baseLayerIds.current);
      setGoesFrame(loaded);
    } catch (caught) {
      if (mine !== goesTicket.current) return;
      setError(caught instanceof Error ? caught.message : "GOES imagery is unavailable.");
      // A failed first load leaves the GOES basemap with no layer at all, and staying on it
      // would show an empty canvas beside the error. A failed sector switch is different:
      // the frame already painted still stands, so only the message is worth showing.
      const instance = map.current;
      if (instance && basemapRef.current === "goes" && goesLayerIds(instance).length === 0) chooseBasemap("standard");
    }
  }

  // Beam-height hover: cursor position lands in a ref on every mousemove, but the tooltip
  // itself only recomputes once per animation frame so a 60 Hz mousemove cannot thrash
  // React. Reassigned each render (like `load.current` above) so it always closes over
  // the current station/frame without re-registering the map's mousemove listener.
  const pendingMove = useRef<{ clientX: number; clientY: number; lat: number; lng: number; point: maplibregl.Point } | null>(null);
  const frameRequested = useRef(false);
  const tooltipHandler = useRef<(clientX: number, clientY: number, lat: number, lng: number, point: maplibregl.Point) => void>(() => {});
  tooltipHandler.current = (clientX, clientY, lat, lng, point) => {
    pendingMove.current = { clientX, clientY, lat, lng, point };
    if (frameRequested.current) return;
    frameRequested.current = true;
    requestAnimationFrame(() => {
      frameRequested.current = false;
      const move = pendingMove.current;
      const instance = map.current;
      if (!move || !instance) { setTooltip(null); return; }
      // Alerts are national and need no station, so they are read first and independently:
      // hovering a warning must identify it even before a radar site has been picked.
      const layers = visibleAlertLayers(instance, { warnings: showWarnings, watches: showWatches });
      const seen = new Set<string>();
      const hovered = (layers.length ? instance.queryRenderedFeatures(move.point, { layers }) : [])
        .map((feature) => feature.properties as unknown as { kind: AlertKind; id: string | null; expires: string | null })
        .filter((properties) => {
          const key = properties.id ?? properties.kind;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        })
        .map((properties) => ({ kind: properties.kind, id: properties.id, expires: properties.expires }));
      const sweep = frame?.sweeps.find((item) => item.id === frame.selected_sweep);
      let beam: Beam | null = null;
      if (station && frame && sweep) {
        const { rangeM, bearingDeg } = groundRangeAndBearing(station.latitude, station.longitude, move.lat, move.lng);
        if (rangeM <= sweep.range_max_m) {
          const beamAglM = beamHeightM(rangeM, sweep.elevation_deg);
          beam = { rangeM, bearingDeg, beamAglM, beamMslM: frame.altitude_m != null ? beamAglM + frame.altitude_m : null };
        }
      }
      if (!beam && hovered.length === 0) { setTooltip(null); return; }
      setTooltip({ x: move.clientX, y: move.clientY, beam, alerts: hovered });
    });
  };

  loadCatalog.current = async (instance: MapLibreMap) => {
    try {
      const response = await fetch(`${api}/v1/stations`);
      if (!response.ok) throw new Error(await responseError(response, "Station catalog is unavailable"));
      const loadedStations: Station[] = await response.json();
      setCatalogFailed(false);
      setStations(loadedStations);
      for (const marker of stationMarkers.current) marker.remove();
      stationMarkers.current = loadedStations.map((item) => {
        const element = document.createElement("button");
        element.type = "button";
        element.className = "storm-station-marker";
        element.textContent = item.id;
        element.setAttribute("aria-label", `${item.id} ${item.name}`);
        element.addEventListener("click", () => load.current(item));
        return new maplibregl.Marker({ element }).setLngLat([item.longitude, item.latitude]).addTo(instance);
      });
      // A link (or shared URL) names the site and product to open; otherwise start at the
      // station nearest the Virginia resorts, computed from the catalog.
      const wanted = readSelectionParams();
      const match = wanted.station ? loadedStations.find((item) => item.id === wanted.station) : undefined;
      if (match) load.current(match, undefined, wanted.product ?? undefined);
      else if (!ticket.current) {
        const [lon, lat] = RESORT_VIEW.center;
        const nearest = nearestStation(loadedStations, lat, lon);
        if (nearest) load.current(nearest, undefined, undefined, false, true);
      }
    } catch {
      setCatalogFailed(true);
    }
  };

  const [lowPowerOn] = useLowPower();
  useEffect(() => {
    map.current?.setPixelRatio(lowPowerOn ? 1 : window.devicePixelRatio || 1);
  }, [lowPowerOn]);

  useEffect(() => {
    if (!mapElement.current) return;
    // Attribution is relocated to the bottom-left so it owns a region of its own; the
    // bottom-right corner belongs to the legends.
    const lowPower = readLowPower();
    // Low power: render at 1x device pixels (4x fewer fragments on HiDPI), skip tile cross-fades
    // and keep a smaller tile cache.
    const instance = new maplibregl.Map({
      container: mapElement.current, style, center: RESORT_VIEW.center, zoom: RESORT_VIEW.zoom, attributionControl: false,
      ...(lowPower ? { pixelRatio: 1, fadeDuration: 0, maxTileCacheSize: 40, canvasContextAttributes: { antialias: false, powerPreference: "low-power" as const } } : {}),
    });
    instance.addControl(new maplibregl.AttributionControl({ compact: false }), "bottom-left");
    map.current = instance;
    // Tile failures are otherwise silent: the readout keeps showing a station and a scan
    // time beside an empty map.
    instance.on("error", (event) => {
      const sourceId = (event as maplibregl.ErrorEvent & { sourceId?: string }).sourceId;
      const status = (event.error as { status?: number } | undefined)?.status;
      if (sourceId?.startsWith(CAPE_LAYER_PREFIX)) {
        setCapeError(status === 410
          ? "SPC MLCAPE analysis expired; waiting for the next analysis."
          : `SPC MLCAPE tiles failed${status ? ` (HTTP ${status})` : ""}.`);
      } else if (sourceId?.startsWith(SNSQ_LAYER_PREFIX)) {
        setSnowSquallError(status === 410
          ? "SPC snow squall parameter expired; waiting for the next analysis."
          : `SPC snow squall parameter tiles failed${status ? ` (HTTP ${status})` : ""}.`);
      } else if (sourceId?.startsWith("composite-")) {
        setCompositeError(status === 410
          ? "MRMS composite expired; waiting for the next frame."
          : `MRMS composite tiles failed (HTTP ${status ?? "error"}).`);
      } else if (sourceId?.startsWith("radar-")) {
        if (status === 410) setError("Volume expired. Reselect the site to load the current volume.");
        else setError(`Level II tiles failed${status ? ` (HTTP ${status})` : ""}.`);
      } else if (sourceId?.startsWith("goes-")) {
        setError(`GOES tiles failed${status ? ` (HTTP ${status})` : ""}.`);
      }
    });
    instance.on("mousemove", (event) => {
      tooltipHandler.current(event.originalEvent.clientX, event.originalEvent.clientY, event.lngLat.lat, event.lngLat.lng, event.point);
    });
    instance.on("mouseout", () => setTooltip(null));
    // Covers both panning and zooming (MapLibre fires `moveend` after either settles), so
    // one listener is enough to catch a Full Disk/CONUS sector change however it happened.
    instance.on("moveend", () => {
      if (basemapRef.current !== "goes") return;
      const bounds = instance.getBounds();
      const sector = goesSectorForView(instance.getZoom(), [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()]);
      if (sector !== goesSector.current) loadGoes(sector);
    });
    instance.on("load", async () => {
      // Captured before any Storm Watch layer is added, so the roads basemap can hide the
      // base style's own country/land layers without hiding anything we added ourselves.
      baseLayerIds.current = instance.getStyle().layers.map((layer) => layer.id);
      // Basemaps and weather overlays are independent of the station catalog. Install them
      // before that request so a catalog outage cannot disable unrelated map layers.
      installBasemaps(instance);
      chooseBasemap(basemapRef.current);
      const initial = overlayState.current;
      addAlertLayers(instance, initial.alerts, { warnings: initial.showWarnings, watches: initial.showWatches });
      if (initial.stateLines) addStateLineLayer(instance, initial.stateLines, initial.showStateLines);
      if (initial.outlook) addOutlookLayers(instance, initial.outlook, initial.showOutlook);
      if (initial.cape) showCapeFrame(instance, initial.cape, initial.showCape);
      if (initial.snowSquall) showSnowSquallFrame(instance, initial.snowSquall, initial.showSnowSquall);
      if (initial.mesoscaleDiscussion) addMesoscaleDiscussionLayers(instance, initial.mesoscaleDiscussion, initial.showMesoscaleDiscussion);
      if (initial.composite) showCompositeFrame(instance, initial.composite, initial.showComposite);
      enforceOverlayOrder(instance);
      for (const resort of RESORTS) {
        const element = document.createElement("div");
        element.className = "storm-resort-marker";
        element.setAttribute("role", "img");
        element.setAttribute("aria-label", `${resort.name} ski resort`);
        element.append(document.createElement("i"), Object.assign(document.createElement("span"), { textContent: resort.name }));
        resortMarkers.current.push(new maplibregl.Marker({ element }).setLngLat([resort.longitude, resort.latitude]).addTo(instance));
      }
      await loadCatalog.current(instance);
    });
    // Clear the ref before removing so a late response cannot call into a dead map.
    return () => {
      map.current = null;
      inFlight.current?.abort();
      for (const marker of referenceMarkers.current) marker.remove();
      referenceMarkers.current = [];
      for (const marker of stationMarkers.current) marker.remove();
      stationMarkers.current = [];
      for (const marker of resortMarkers.current) marker.remove();
      resortMarkers.current = [];
      instance.remove();
    };
  }, []);

  // Rings and spokes are a pure function of the station and the unit system, so they are
  // owned by an effect rather than redrawn by hand at each call site that changes either.
  useEffect(() => {
    const instance = map.current;
    if (!instance || !station) return;
    referenceMarkers.current = drawStationReference(instance, station, units, referenceMarkers.current);
  }, [station, units]);

  // Deliberately not keyed to `station`: the hazard overlay is national and must paint
  // before any site is selected, and it keeps refreshing while a user studies one storm.
  useEffect(() => {
    const controller = new AbortController();
    let timer = 0;
    async function pull() {
      try {
        const response = await fetch(`${api}/v1/alerts`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "Severe weather alerts are unavailable"));
        const loaded: AlertCollection = await response.json();
        setAlerts(loaded);
        // A partial upstream failure still returns the other half, so this reports which
        // half is missing rather than discarding a payload that is mostly good.
        setAlertsError(alertSourcesMessage(loaded.sources));
      } catch (caught) {
        if (controller.signal.aborted) return;
        // Never writes to `error`: that status line belongs to radar, and a missing alert
        // feed must not read as a failure to load the imagery the user came for.
        setAlertsError(caught instanceof Error ? caught.message : "Severe weather alerts are unavailable.");
      }
    }
    pull();
    timer = window.setInterval(() => { if (!document.hidden) void pull(); }, ALERT_POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    const instance = map.current;
    if (!instance?.isStyleLoaded()) return;
    addAlertLayers(instance, alerts, { warnings: showWarnings, watches: showWatches });
  }, [alerts, showWarnings, showWatches]);

  // MRMS is polled only while shown; a failed refresh keeps the last painted frame.
  useEffect(() => {
    if (!showComposite) return;
    const controller = new AbortController();
    async function pull() {
      try {
        const response = await fetch(`${api}/v1/composite/latest`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "MRMS composite is unavailable"));
        setComposite(await response.json() as Composite);
        setCompositeError("");
      } catch (caught) {
        if (!controller.signal.aborted) setCompositeError(caught instanceof Error ? caught.message : "MRMS composite is unavailable.");
      }
    }
    void pull();
    const timer = window.setInterval(() => { if (!document.hidden) void pull(); }, COMPOSITE_POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [showComposite]);

  useEffect(() => {
    const instance = map.current;
    if (!instance?.isStyleLoaded()) return;
    if (composite) showCompositeFrame(instance, composite, showComposite);
    enforceOverlayOrder(instance);
  }, [composite, showComposite]);

  // State boundaries are a static local asset. Fetch them only once the user asks for the
  // layer, then keep the parsed document so later basemap/layer switches cost no I/O.
  useEffect(() => {
    if (!showStateLines || stateLines) return;
    const controller = new AbortController();
    async function pull() {
      setStateLinesError("");
      try {
        const response = await fetch("/us-states.json", { signal: controller.signal });
        if (!response.ok) throw new Error(`State boundaries failed to load (HTTP ${response.status}).`);
        const loaded = await response.json() as Partial<GeoJSON.FeatureCollection>;
        if (loaded.type !== "FeatureCollection" || !Array.isArray(loaded.features)) {
          throw new Error("State boundary data is not valid GeoJSON.");
        }
        setStateLines(loaded as GeoJSON.FeatureCollection);
      } catch (caught) {
        if (!controller.signal.aborted) setStateLinesError(caught instanceof Error ? caught.message : "State boundaries are unavailable.");
      }
    }
    void pull();
    return () => controller.abort();
  }, [showStateLines, stateLines]);

  // Forecast overlays are live but optional: no SPC request is made until the layer is on.
  // A failed refresh leaves the last successfully painted forecast in place.
  useEffect(() => {
    if (!showOutlook) return;
    const controller = new AbortController();
    async function pull() {
      try {
        const response = await fetch(`${api}/v1/outlooks/day1`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "Day 1 convective outlook is unavailable"));
        const loaded = await response.json() as Day1Outlook;
        setOutlook(loaded);
        setOutlookError(loaded.status === "stale" ? "SPC is temporarily unavailable; showing the last Day 1 outlook." : "");
      } catch (caught) {
        if (!controller.signal.aborted) setOutlookError(caught instanceof Error ? caught.message : "Day 1 convective outlook is unavailable.");
      }
    }
    void pull();
    const timer = window.setInterval(() => { if (!document.hidden) void pull(); }, OUTLOOK_POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [showOutlook]);

  useEffect(() => {
    if (!showCape) return;
    const controller = new AbortController();
    async function pull() {
      try {
        const response = await fetch(`${api}/v1/cape/latest`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "CAPE analysis is unavailable"));
        const loaded = await response.json() as CapeFrame;
        setCape(loaded);
        setCapeError(loaded.status === "stale" ? "SPC is temporarily unavailable; showing the last CAPE analysis." : "");
      } catch (caught) {
        if (!controller.signal.aborted) setCapeError(caught instanceof Error ? caught.message : "CAPE analysis is unavailable.");
      }
    }
    void pull();
    const timer = window.setInterval(() => { if (!document.hidden) void pull(); }, CAPE_POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [showCape]);

  useEffect(() => {
    if (!showSnowSquall) return;
    const controller = new AbortController();
    async function pull() {
      try {
        const response = await fetch(`${api}/v1/snowsquall/latest`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "Snow squall parameter is unavailable"));
        const loaded = await response.json() as SnowSquallFrame;
        setSnowSquall(loaded);
        setSnowSquallError(loaded.status === "stale" ? "SPC is temporarily unavailable; showing the last snow squall analysis." : "");
      } catch (caught) {
        if (!controller.signal.aborted) setSnowSquallError(caught instanceof Error ? caught.message : "Snow squall parameter is unavailable.");
      }
    }
    void pull();
    const timer = window.setInterval(() => { if (!document.hidden) void pull(); }, SNSQ_POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [showSnowSquall]);

  useEffect(() => {
    if (!showMesoscaleDiscussion) return;
    const controller = new AbortController();
    async function pull() {
      try {
        const response = await fetch(`${api}/v1/mesoscale-discussions/latest`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "Mesoscale discussions are unavailable"));
        const loaded = await response.json() as MesoscaleDiscussionCollection;
        setMesoscaleDiscussion(loaded);
        setMesoscaleDiscussionError(loaded.status === "stale" ? "SPC is temporarily unavailable; showing the last mesoscale discussions." : "");
      } catch (caught) {
        if (!controller.signal.aborted) setMesoscaleDiscussionError(caught instanceof Error ? caught.message : "Mesoscale discussions are unavailable.");
      }
    }
    void pull();
    const timer = window.setInterval(() => { if (!document.hidden) void pull(); }, MESOSCALE_DISCUSSION_POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [showMesoscaleDiscussion]);

  useEffect(() => {
    const instance = map.current;
    if (!instance?.isStyleLoaded()) return;
    if (stateLines) addStateLineLayer(instance, stateLines, showStateLines);
    else setStateLinesVisible(instance, false);
    if (outlook) addOutlookLayers(instance, outlook, showOutlook);
    else setOutlookVisible(instance, false);
    if (cape) showCapeFrame(instance, cape, showCape);
    else setCapeVisible(instance, false);
    if (snowSquall) showSnowSquallFrame(instance, snowSquall, showSnowSquall);
    else setSnowSquallVisible(instance, false);
    if (mesoscaleDiscussion) addMesoscaleDiscussionLayers(instance, mesoscaleDiscussion, showMesoscaleDiscussion);
    else setMesoscaleDiscussionVisible(instance, false);
    enforceOverlayOrder(instance);
  }, [stateLines, showStateLines, outlook, showOutlook, cape, showCape, snowSquall, showSnowSquall, mesoscaleDiscussion, showMesoscaleDiscussion]);

  useEffect(() => {
    if (!frame) return;
    const id = `radar-${frame.frame}-${frame.selected_sweep}-${frame.selected_product}`;
    if (map.current?.getLayer(id)) map.current.setPaintProperty(id, "raster-opacity", opacity);
  }, [opacity, frame]);

  function chooseBasemap(next: Basemap) {
    setBasemap(next);
    basemapRef.current = next;
    const instance = map.current;
    if (!instance) return;
    if (instance.getLayer("nasa")) instance.setLayoutProperty("nasa", "visibility", next === "nasa" ? "visible" : "none");
    if (instance.getLayer("satellite")) instance.setLayoutProperty("satellite", "visibility", next === "satellite" ? "visible" : "none");
    if (instance.getLayer("roads")) instance.setLayoutProperty("roads", "visibility", next === "roads" ? "visible" : "none");
    // GOES tiles arrive frame-scoped from an async `/latest` fetch, so unlike the static
    // basemaps above the layer may not exist yet on the first switch to it.
    for (const id of goesLayerIds(instance)) {
      instance.setLayoutProperty(id, "visibility", next === "goes" ? "visible" : "none");
    }
    applyBaseStyleVisibility(instance, next, baseLayerIds.current);
    enforceOverlayOrder(instance);
    if (next === "goes") {
      const bounds = instance.getBounds();
      const sector = goesSectorForView(instance.getZoom(), [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()]);
      if (sector !== goesSector.current) loadGoes(sector);
    }
  }

  /** Swap the visible elevation/moment with no network round trip.
   *
   *  A tile URL and its coverage bounds are fully determined by the frame, sweep and
   *  product — all of which the client already holds — so re-asking `/latest` only to be
   *  told the same thing is pure latency. `/latest` stays for actually loading a frame.
   */
  function selectView(nextSweepId: string, preferredProduct: string) {
    const instance = map.current;
    if (!frame || !instance) return;
    const entry = frame.sweeps.find((item) => item.id === nextSweepId) ?? frame.sweeps[0];
    // Mirrors the backend's fallback: a surveillance cut carries no velocity.
    const product = entry.products.includes(preferredProduct) ? preferredProduct : entry.products[0];
    const next: Frame = { ...frame, selected_sweep: entry.id, selected_product: product, tile_template: tileTemplate(frame, entry.id, product), bounds: sweepBounds(frame, entry) };
    paintRadar(instance, next);
    setFrame(next);
  }

  // Keep the GOES basemap current: a scan lands every 5–10 minutes and nothing else would
  // reload it between pans. Hidden tabs skip the poll; the backend serves a cached frame.
  useEffect(() => {
    if (basemap !== "goes") return;
    const timer = window.setInterval(() => {
      if (!document.hidden && goesSector.current) void loadGoes(goesSector.current);
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [basemap]);

  const spcNote = "SPC unreachable; showing last copy";
  const alertsDegraded = Object.values(alerts.sources ?? {}).includes("unavailable");
  useReportDataAge("composite", showComposite && composite ? { label: COMPOSITE_LABEL, observedAt: composite.observed_at, cadenceS: COMPOSITE_CADENCE_S } : null);
  useReportDataAge("radar", frame ? { label: `Level II · ${frame.station.id}`, observedAt: frame.observed_at, cadenceS: RADAR_CADENCE_S } : null);
  useReportDataAge("basemap-goes", basemap === "goes" && goesFrame ? {
    label: `GOES ${goesFrame.sector === "conus" ? "CONUS" : "Full Disk"} IR`,
    observedAt: goesFrame.observed_at, cadenceS: goesFrame.cadence_s,
    note: goesFrame.newer_scan_pending ? "Showing previous scan; newer one is loading" : undefined,
  } : null);
  useReportDataAge("basemap-viirs", basemap === "nasa" ? {
    label: "VIIRS true color", observedAt: `${viirsDate()}T00:00:00Z`, cadenceS: null,
    display: `Daily · ${viirsDate()}`, note: "Composite refreshes once a day",
  } : null);
  useReportDataAge("alerts", alerts.updated_at ? {
    label: "NWS warnings & watches", observedAt: alerts.updated_at, cadenceS: ALERTS_CADENCE_S,
    degraded: alertsDegraded, note: alertsDegraded ? "A feed is unreachable; showing last copy" : undefined,
  } : null);
  useReportDataAge("outlook", showOutlook && outlook?.issued_at ? {
    label: "SPC Day 1 convective outlook (issued)", observedAt: outlook.issued_at, cadenceS: null,
    degraded: outlook.status === "stale", note: outlook.status === "stale" ? spcNote : undefined,
  } : null);
  useReportDataAge("cape", showCape && cape?.observed_at ? {
    label: "SPC MLCAPE", observedAt: cape.observed_at, cadenceS: SPC_RASTER_CADENCE_S,
    degraded: cape.status === "stale", note: cape.status === "stale" ? spcNote : undefined,
  } : null);
  useReportDataAge("snsq", showSnowSquall && snowSquall?.observed_at ? {
    label: "SPC snow squall parameter", observedAt: snowSquall.observed_at, cadenceS: SPC_RASTER_CADENCE_S,
    degraded: snowSquall.status === "stale", note: snowSquall.status === "stale" ? spcNote : undefined,
  } : null);

  const product = frame?.products.find((item) => item.id === frame.selected_product);
  const selectedProduct = frame?.selected_product ?? null;
  useEffect(() => {
    if (!station) return;
    publishSelection({ station: station.id, product: selectedProduct });
    const params = new URLSearchParams(window.location.search);
    params.set("station", station.id);
    if (selectedProduct) params.set("product", selectedProduct);
    window.history.replaceState(null, "", `?${params.toString()}`);
  }, [station, selectedProduct]);
  usePageTitle(station ? `${station.id}${product ? ` ${product.label}` : ""}` : null);
  // The backend already returns the full product catalog regardless of what the current
  // sweep carries — velocity lives only on Doppler split cuts, so filtering this to the
  // current sweep (as this used to) meant it could never appear from the default
  // surveillance sweep. Selecting an unlisted-for-this-sweep product hops sweeps instead.
  const products = frame?.products ?? [];
  const status = error || (loadingFrame ? "Fetching latest volume…" : tilesPending ? "Rendering tiles…" : station ? "" : "Choose a radar site above, or click one on the map.");
  const visibleAlertTiers: AlertTier[] = [];
  if (showWarnings) visibleAlertTiers.push("warning");
  if (showWatches) visibleAlertTiers.push("watch");
  const layerErrors = [
    (showWarnings || showWatches) ? alertsError : "",
    showStateLines ? stateLinesError : "",
    showOutlook ? outlookError : "",
    showCape ? capeError : "",
    showSnowSquall ? snowSquallError : "",
    showMesoscaleDiscussion ? mesoscaleDiscussionError : "",
    showComposite ? compositeError : "",
  ].filter(Boolean);
  const productToggles: ProductToggle[] = [
    { id: "composite", group: "Radar", label: "Composite reflectivity", source: "MRMS", active: showComposite, onToggle: () => setShowComposite((current) => !current) },
    { id: "warnings", group: "Hazards", label: "Warnings (TOR/SVR)", source: "NWS", active: showWarnings, onToggle: () => setShowWarnings((current) => !current) },
    { id: "watches", group: "Hazards", label: "Watches (TOR/SVR)", source: "NWS", active: showWatches, onToggle: () => setShowWatches((current) => !current) },
    { id: "outlook", group: "Hazards", label: "Day 1 convective outlook", source: "SPC", active: showOutlook, onToggle: () => setShowOutlook((current) => !current) },
    { id: "mesoscale-discussions", group: "Hazards", label: "Mesoscale discussions", source: "SPC", active: showMesoscaleDiscussion, onToggle: () => setShowMesoscaleDiscussion((current) => !current) },
    { id: "snow-squall", group: "Atmosphere", label: "Snow squall parameter", source: "SPC", active: showSnowSquall, onToggle: () => setShowSnowSquall((current) => !current) },
    { id: "cape", group: "Atmosphere", label: "Instability (MLCAPE)", source: "SPC", active: showCape, onToggle: () => setShowCape((current) => !current) },
    { id: "state-lines", group: "Reference", label: "State lines", active: showStateLines, onToggle: () => setShowStateLines((current) => !current) },
  ];
  useImperativeHandle(ref, () => ({
    apply(action) {
      if (action.type === "focus") {
        const resort = RESORTS.find((item) => item.id === action.resort);
        if (resort) map.current?.flyTo({ center: [resort.longitude, resort.latitude], zoom: 10 });
      } else if (action.type === "layer") {
        const toggle = productToggles.find((item) => item.id === action.layer);
        if (toggle && toggle.active !== action.on) toggle.onToggle();
      } else if (action.type === "basemap") {
        chooseBasemap(action.basemap);
      } else if (action.type === "product") {
        // sweepForProduct hops to a sweep that carries it (velocity lives only on Doppler cuts).
        if (frame) selectView(sweepForProduct(frame, frame.selected_sweep, action.product).id, action.product);
      } else if (action.type === "elevation") {
        // The sweep nearest the asked elevation that carries the product on screen.
        const carrying = frame?.sweeps.filter((item) => item.products.includes(frame.selected_product)) ?? [];
        const nearest = carrying.reduce<Sweep | undefined>((best, item) =>
          !best || Math.abs(item.elevation_deg - action.degrees) < Math.abs(best.elevation_deg - action.degrees) ? item : best, undefined);
        if (frame && nearest) selectView(nearest.id, frame.selected_product);
      } else if (action.type === "opacity") {
        setOpacity(action.value);
      } else {
        const resort = action.type === "nearest_station" ? RESORTS.find((item) => item.id === action.resort) : undefined;
        const next = action.type === "station"
          ? stations.find((item) => item.id === action.station)
          : resort && nearestStation(stations, resort.latitude, resort.longitude);
        if (next) load.current(next, undefined, action.product, true);
      }
    },
  }));
  // The legend describes Level II once a site is loaded, else the composite beneath it.
  const legendProduct: ProductInfo | undefined = product
    ?? (showComposite && composite ? { ...composite.product, label: COMPOSITE_LABEL } : undefined);

  const tooltipFlipX = typeof window !== "undefined" && tooltip ? tooltip.x > window.innerWidth - 200 : false;
  const tooltipFlipY = typeof window !== "undefined" && tooltip ? tooltip.y > window.innerHeight - 200 : false;

  // What a closed control section shows in its header.
  const radarSummary = station ? `${station.id}${product ? ` · ${product.id}` : ""}` : "No site";
  const overlaySummary = layerErrors.length ? "Error" : `${productToggles.filter((toggle) => toggle.active).length} on`;

  const backendDown = statusDown || catalogFailed;
  const retry = () => {
    setRetryKey((key) => key + 1);
    if (map.current) void loadCatalog.current(map.current);
  };
  const tooltipRow = "flex items-baseline justify-between gap-3 text-storm-text [&:not(:last-child)]:mb-1 [&>span:first-child]:font-sans [&>span:first-child]:text-storm-text-muted [&>span:last-child]:text-storm-sm";

  return (
    <main className="storm group/s flex h-dvh flex-col overflow-hidden bg-storm-canvas text-storm-text" data-progress={progress ? "" : undefined}>
      <Masthead
        onRefresh={station ? () => load.current(station, frame?.selected_sweep, frame?.selected_product, false) : undefined}
        onBackendDown={setStatusDown}
        retryKey={retryKey}
      >
        {headerExtra}
      </Masthead>
      <h1 className="sr-only">Radar map</h1>
      {/* Regions (ADR-0048): the control panel docks left on desktop and becomes a bottom
          sheet on phones (column-reverse puts it under the map); the map fills the rest. */}
      <div className="flex min-h-0 flex-1 max-[680px]:flex-col-reverse">
        <ControlPanel initiallyOpen={["radar", "overlays"]} sections={[
          { id: "radar", title: "Radar", icon: ICONS.radar, summary: radarSummary, content: (<>
        <StationCombobox stations={stations} value={station} onSelect={(next) => load.current(next)} disabled={loadingFrame} />
        {frame && (
          <p className="mt-2 flex justify-between gap-4 text-xs text-storm-text-muted">
            Scan time <time dateTime={frame.observed_at} className="font-mono text-storm-text-secondary">{SCAN_TIME.format(new Date(frame.observed_at))} UTC</time>
          </p>
        )}
        {backendDown && (
          <div>
            <StatusMessage variant="error">Map data is unavailable right now.</StatusMessage>
            <button type="button" className={`${btnOutline} mt-2`} onClick={retry}>Retry</button>
          </div>
        )}
        {!backendDown && status && <StatusMessage variant={error ? "error" : "info"}>{status}</StatusMessage>}
        {frame && station && (
          <>
            <label className={panelLabel} htmlFor="plan-elevation">Elevation</label>
            <select className={`${field} storm-select`} id="plan-elevation" value={frame.selected_sweep} disabled={loadingFrame}
              onChange={(event) => selectView(event.target.value, frame.selected_product)}>
              {frame.sweeps.map((item) => <option key={item.id} value={item.id}>{sweepLabel(item, units)}</option>)}
            </select>
            <label className={panelLabel} htmlFor="plan-product">Product</label>
            <select className={`${field} storm-select`} id="plan-product" value={frame.selected_product} disabled={loadingFrame}
              onChange={(event) => selectView(sweepForProduct(frame, frame.selected_sweep, event.target.value).id, event.target.value)}>
              {products.map((item) => {
                const target = sweepForProduct(frame, frame.selected_sweep, item.id);
                const hop = target.id !== frame.selected_sweep;
                return <option key={item.id} value={item.id}>{item.label}{hop ? ` · ${target.elevation_deg.toFixed(1)}° ${target.mode === "doppler" ? "CD" : "CS"}` : ""}</option>;
              })}
            </select>
            <label className={panelLabel} htmlFor="plan-opacity">Opacity <span className={panelValue}>{Math.round(opacity * 100)}%</span></label>
            <input className="storm-range mt-2 block w-full accent-storm-primary" id="plan-opacity" type="range" min={0} max={1} step={0.05} value={opacity} onChange={(event) => setOpacity(Number(event.target.value))} />
          </>
        )}
          </>) },
          { id: "overlays", title: "Overlays", icon: ICONS.layers, summary: overlaySummary, content: <ProductPicker toggles={productToggles} errors={layerErrors} /> },
          { id: "basemap", title: "Basemap", icon: ICONS.map, summary: BASEMAP_LABELS[basemap], content: <BasemapPicker value={basemap} onChange={chooseBasemap} /> },
        ]} />
        {/* The map area is a size container so the attribution strip can cap its width
            against the legend column (map.css). */}
        <div className="relative min-h-0 min-w-0 flex-1 [container-type:size]">
          <div id="map" ref={mapElement} aria-label="Interactive radar station map" className="h-full w-full" />
          {/* Legends for the active layers float bottom-right over the map (top-right on phones,
              where the attribution strip spans the bottom), scrolling if they outgrow it. */}
          <div className="absolute bottom-[var(--gutter)] right-[var(--gutter)] z-10 flex max-h-[calc(100%-var(--gutter)*2)] w-[min(var(--overlay-rail-width),calc(100%-var(--gutter)*2))] flex-col items-end gap-2 overflow-y-auto overscroll-contain group-data-[progress]/s:bottom-[calc(var(--gutter)+var(--feature-progress-height))] group-data-[progress]/s:max-h-[calc(100%-var(--gutter)*2-var(--feature-progress-height))] max-[680px]:bottom-auto max-[680px]:top-[var(--gutter)] max-[680px]:max-h-[45%] max-[680px]:w-[min(220px,calc(100%-var(--gutter)*2))]">
            {(showWarnings || showWatches) && <AlertLegend alerts={alerts} visibleTiers={visibleAlertTiers} />}
            {showOutlook && <OutlookLegend outlook={outlook} />}
            {showCape && <CapeLegend frame={cape} />}
            {showSnowSquall && <SnowSquallLegend frame={snowSquall} />}
            {showMesoscaleDiscussion && <MesoscaleDiscussionLegend collection={mesoscaleDiscussion} />}
            <ProductLegend product={legendProduct} />
          </div>
          <FeatureProgress progress={progress} />
        </div>
      </div>
      {tooltip && (
        <div
          className="pointer-events-none fixed z-[25] whitespace-nowrap rounded-xs border border-storm-border bg-storm-panel p-2 font-mono text-xs shadow-panel"
          aria-hidden="true"
          style={{ left: tooltip.x, top: tooltip.y, transform: `translate(${tooltipFlipX ? "calc(-100% - 14px)" : "14px"}, ${tooltipFlipY ? "calc(-100% - 14px)" : "14px"})` }}
        >
          {tooltip.alerts.map((alert) => (
            <div className={tooltipRow} key={alert.id ?? alert.kind}><span>{alertLabel(alert.kind)}</span><span>{expiresIn(alert.expires)}</span></div>
          ))}
          {tooltip.beam && (
            <>
              <div className={tooltipRow}><span>Range</span><span>{formatDistance(tooltip.beam.rangeM, units)}</span></div>
              <div className={tooltipRow}><span>Azimuth</span><span>{Math.round(tooltip.beam.bearingDeg)}°</span></div>
              <div className={tooltipRow}>
                <span>Beam</span>
                <span>{formatAltitude(tooltip.beam.beamAglM, units)} AGL{tooltip.beam.beamMslM != null ? ` · ${formatAltitude(tooltip.beam.beamMslM, units)} MSL` : ""}</span>
              </div>
            </>
          )}
        </div>
      )}
    </main>
  );
}

/** Replace the tiles, tearing down the working layer only once the new one is in place so
 *  a failed add cannot leave the map blank. */
function showRadar(instance: MapLibreMap, next: Frame, opacity: number) {
  const id = `radar-${next.frame}-${next.selected_sweep}-${next.selected_product}`;
  const stale = instance.getStyle().layers.map((layer) => layer.id).filter((layer) => layer.startsWith("radar-") && layer !== id);
  if (!instance.getSource(id)) {
    instance.addSource(id, {
      type: "raster", tiles: [`${api}${next.tile_template}`], tileSize: 256,
      // Without an extent the map requests tiles across the whole viewport, and each one
      // outside radar range still costs a full server-side render.
      bounds: next.bounds, minzoom: 4, maxzoom: 12, attribution: "Radar: NOAA NEXRAD",
    });
    instance.addLayer(
      { id, type: "raster", source: id, paint: { "raster-opacity": opacity, "raster-resampling": "nearest" } },
      alertOverlayAnchor(instance),
    );
  }
  for (const old of stale) {
    if (instance.getLayer(old)) instance.removeLayer(old);
    if (instance.getSource(old)) instance.removeSource(old);
  }
  enforceOverlayOrder(instance);
}

/** Static optional basemaps exist regardless of whether the station catalog is reachable. */
function installBasemaps(instance: MapLibreMap): void {
  if (!instance.getSource("nasa")) {
    instance.addSource("nasa", {
      type: "raster",
      tiles: [viirsTiles()],
      tileSize: 256,
      maxzoom: 9,
      attribution: "Imagery: NASA Global Imagery Browse Services",
    });
    instance.addLayer({ id: "nasa", type: "raster", source: "nasa", layout: { visibility: "none" } });
  }
  if (!instance.getSource("satellite")) {
    instance.addSource("satellite", {
      type: "raster",
      tiles: [ESRI_IMAGERY_TILES],
      tileSize: 256,
      maxzoom: 19,
      attribution: "Imagery: Esri, Maxar, Earthstar Geographics",
    });
    instance.addLayer({ id: "satellite", type: "raster", source: "satellite", layout: { visibility: "none" } });
  }
  if (!instance.getSource("roads")) {
    instance.addSource("roads", {
      type: "raster",
      tiles: [ESRI_ROADS_TILES],
      tileSize: 256,
      maxzoom: 19,
      attribution: "Roads: Esri",
    });
    instance.addLayer({ id: "roads", type: "raster", source: "roads", layout: { visibility: "none" } });
  }
}

/** The frame-scoped layers `showGoes` adds, which unlike the static basemaps only exist
 *  once a `/latest` fetch has answered. */
function goesLayerIds(instance: MapLibreMap): string[] {
  return instance.getStyle().layers.map((layer) => layer.id).filter((id) => id.startsWith("goes-"));
}

/** Show or hide the base style's own land/country polygons.
 *
 *  Only `standard` keeps them: every other basemap is a full-coverage raster that would
 *  otherwise merely sit on top of them, and roads is a transparent reference layer that
 *  would double them. GOES differs in timing rather than intent — its layer arrives from
 *  an async fetch, so the base style has to stay up until those pixels exist or a slow or
 *  failed load leaves nothing on the canvas at all.
 */
function applyBaseStyleVisibility(instance: MapLibreMap, basemap: Basemap, baseLayerIds: string[]) {
  const visible = basemap === "standard" || (basemap === "goes" && goesLayerIds(instance).length === 0);
  for (const id of baseLayerIds) {
    if (instance.getLayer(id)) instance.setLayoutProperty(id, "visibility", visible ? "visible" : "none");
  }
}

/** Same add-new-then-remove-stale swap as `showRadar`, keyed by sector + frame id since
 *  GOES-East and GOES-West update on independent schedules and a sector switch (Full
 *  Disk <-> CONUS) is itself a new source, not just a new frame of the same one. */
function showGoes(instance: MapLibreMap, next: GoesFrame, baseLayerIds: string[]) {
  const id = `goes-${next.sector}-${next.frame}`;
  const stale = goesLayerIds(instance).filter((layer) => layer !== id);
  if (!instance.getSource(id)) {
    instance.addSource(id, {
      type: "raster", tiles: [`${api}${next.tile_template}`], tileSize: 256,
      bounds: next.bounds, attribution: "Imagery: NOAA / GOES-19 (East), GOES-18 (West)",
    });
    instance.addLayer(
      { id, type: "raster", source: id },
      alertOverlayAnchor(instance),
    );
  }
  for (const old of stale) {
    if (instance.getLayer(old)) instance.removeLayer(old);
    if (instance.getSource(old)) instance.removeSource(old);
  }
  enforceOverlayOrder(instance);
  // GOES now owns the canvas, so the base style underneath it can go.
  applyBaseStyleVisibility(instance, "goes", baseLayerIds);
}

/** Same add-new-then-remove-stale swap as `showRadar`, for the MRMS national mosaic. */
function showCompositeFrame(instance: MapLibreMap, next: Composite, visible: boolean) {
  const id = `composite-${next.frame}`;
  const stale = instance.getStyle().layers.map((layer) => layer.id).filter((layer) => layer.startsWith("composite-") && layer !== id);
  if (!instance.getSource(id)) {
    instance.addSource(id, { type: "raster", tiles: [`${api}${next.tile_template}`], tileSize: 256, bounds: next.bounds, minzoom: 3, maxzoom: 8, attribution: "NOAA MRMS" });
    instance.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": 0.8, "raster-resampling": "nearest" } }, alertOverlayAnchor(instance));
  }
  instance.setLayoutProperty(id, "visibility", visible ? "visible" : "none");
  for (const old of stale) {
    if (instance.getLayer(old)) instance.removeLayer(old);
    if (instance.getSource(old)) instance.removeSource(old);
  }
}
