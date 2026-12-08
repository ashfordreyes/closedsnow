export const CHAT_ENDPOINT = "/api/v1/chat/completions";
export const CHAT_MODEL = "closedsnow-guide";
export const CHAT_MESSAGE_LIMIT = 20;
export const FEEDBACK_ENDPOINT = "/api/v1/feedback";

/** How a user rates one guide answer. Only the score and the turn id are sent (ADR-0049). */
export const RATINGS = ["bad", "fine", "good"] as const;
export type Rating = (typeof RATINGS)[number];

export type FeedbackRequest = {
  turn_id: string;
  rating: Rating;
};

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

export type ChatRequest = {
  model: typeof CHAT_MODEL;
  stream: true;
  messages: ChatMessage[];
};

export type ChatChunk = {
  choices: [{ delta: { content: string } }];
};

export type ChatErrorBody = {
  error: { message: string };
};

/** Map layers the guide may switch; the ids are the overlay toggle ids in RadarMap. */
export const MAP_LAYERS = ["snow-squall", "composite", "warnings", "watches", "outlook", "mesoscale-discussions", "cape", "state-lines"] as const;
export type MapLayer = (typeof MAP_LAYERS)[number];

/** What the guide can ask the map to do. It rides the stream as `closedsnow.map_actions` (ADR-0046). */
export const BASEMAPS = ["standard", "nasa", "satellite", "roads", "goes"] as const;
export type BasemapId = (typeof BASEMAPS)[number];
/** Radar product ids, as served by radar/ (reflectivity is dBZ). */
export const RADAR_PRODUCTS = ["reflectivity", "velocity", "spectrum_width", "differential_reflectivity", "correlation_coefficient"] as const;
export type RadarProductId = (typeof RADAR_PRODUCTS)[number];
export type ResortId = "massanutten" | "wintergreen";

export type MapAction =
  | { type: "focus"; resort: ResortId }
  | { type: "layer"; layer: MapLayer; on: boolean }
  | { type: "station"; station: string; product?: RadarProductId }
  | { type: "nearest_station"; resort: ResortId; product?: RadarProductId }
  | { type: "basemap"; basemap: BasemapId }
  | { type: "product"; product: RadarProductId }
  | { type: "elevation"; degrees: number }
  | { type: "opacity"; value: number };

/** Model-driven input is untrusted: keep only well-formed actions. */
export function parseMapActions(value: unknown): MapAction[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item): MapAction[] => {
    const a = item as Record<string, unknown> | null;
    const resort = a?.resort === "massanutten" || a?.resort === "wintergreen" ? a.resort : null;
    const product = RADAR_PRODUCTS.find((id) => id === a?.product);
    // A product that is present but unknown drops the whole action, like any other bad field.
    const badProduct = a?.product != null && !product;
    if (a?.type === "focus" && (a.resort === "massanutten" || a.resort === "wintergreen")) return [{ type: "focus", resort: a.resort }];
    if (a?.type === "layer" && MAP_LAYERS.includes(a.layer as MapLayer) && typeof a.on === "boolean") return [{ type: "layer", layer: a.layer as MapLayer, on: a.on }];
    if (a?.type === "station" && typeof a.station === "string" && /^[A-Z0-9]{4}$/.test(a.station) && !badProduct) return [{ type: "station", station: a.station, ...(product && { product }) }];
    if (a?.type === "nearest_station" && resort && !badProduct) return [{ type: "nearest_station", resort, ...(product && { product }) }];
    if (a?.type === "basemap" && BASEMAPS.includes(a.basemap as BasemapId)) return [{ type: "basemap", basemap: a.basemap as BasemapId }];
    if (a?.type === "elevation" && typeof a.degrees === "number" && a.degrees >= 0 && a.degrees <= 20) return [{ type: "elevation", degrees: a.degrees }];
    if (a?.type === "opacity" && typeof a.value === "number" && a.value >= 0 && a.value <= 1) return [{ type: "opacity", value: a.value }];
    if (a?.type === "product" && product) return [{ type: "product", product }];
    return [];
  });
}

/** The guide's own stream event, sent before the text (ADR-0046, ADR-0049). */
export type GuideExtension = {
  mapActions: MapAction[];
  /** Id of the logged turn, present when the guide logs turns; the page rates the answer by it. */
  turnId?: string;
};

export function parseExtension(value: unknown): GuideExtension {
  const ext = value as Record<string, unknown> | null;
  const turnId = ext?.turn_id;
  return {
    mapActions: parseMapActions(ext?.map_actions),
    ...(typeof turnId === "string" && /^[0-9a-f]{32}$/.test(turnId) && { turnId }),
  };
}
