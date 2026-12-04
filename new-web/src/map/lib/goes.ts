export type GoesSector = "full-disk" | "conus";

export type GoesFrame = {
  sector: GoesSector;
  frame: string;
  observed_at: string;
  cadence_s: number;
  /** A newer scan exists upstream but is still being prepared; this is the previous one. */
  newer_scan_pending?: boolean;
  bounds: [number, number, number, number];
  tile_template: string;
};

// Mirrors `backend/app/goes.py`'s CONUS_BOUNDS — the region GOES-East's CONUS product
// actually covers, so a view outside it stays on Full Disk even at high zoom.
const CONUS_BOUNDS: [number, number, number, number] = [-135, 10, -60, 55];

// Below this zoom the whole-earth view is what the user is looking at; above it, once
// they've also panned inside CONUS_BOUNDS, the sharper CONUS sector is the better view.
const CONUS_ZOOM_THRESHOLD = 4;

function within(view: [number, number, number, number], box: [number, number, number, number]): boolean {
  const [west, south, east, north] = view;
  const [boxWest, boxSouth, boxEast, boxNorth] = box;
  return west >= boxWest && east <= boxEast && south >= boxSouth && north <= boxNorth;
}

/** Which GOES sector best serves the current map view: CONUS once zoomed into the
 *  continental US, Full Disk everywhere else (including zoomed-in views elsewhere on
 *  Earth, which CONUS simply doesn't cover). */
export function goesSectorForView(zoom: number, viewBounds: [number, number, number, number]): GoesSector {
  return zoom >= CONUS_ZOOM_THRESHOLD && within(viewBounds, CONUS_BOUNDS) ? "conus" : "full-disk";
}
