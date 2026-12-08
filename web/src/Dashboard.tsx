import { useRef, useState } from "react";
import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import "./map/map.css";
import ChatPanel from "./chat/ChatPanel";
import LowPowerSync from "./map/components/LowPowerSync";
import RadarMap, { type MapHandle } from "./map/components/RadarMap";
import { btnFilled } from "./map/ui";

// The dashboard: the radar map with the guide chat docked beside it (ADR-0045).
// Vite cannot bundle MapLibre's inline worker, so load the standalone one as a hashed asset.
maplibregl.setWorkerUrl(workerUrl);

export default function Dashboard() {
  // Docked beside the map from 1280px; a drawer over it on narrower screens. It opens by
  // default only from 1536px, where the map keeps enough room beside it (ADR-0048).
  const map = useRef<MapHandle>(null);
  const [chatOpen, setChatOpen] = useState(() => window.matchMedia("(min-width: 1536px)").matches);

  return (
    <div className="flex h-dvh bg-storm-canvas">
      <LowPowerSync />
      {/* `contain: layout` makes this the containing block for the map's fixed elements (the
          cursor tooltip, positioned from client coordinates), so they stay inside the map area. */}
      <div className="relative min-w-0 flex-1 [contain:layout]">
        <RadarMap
          ref={map}
          headerExtra={!chatOpen && (
            <button type="button" className={btnFilled} aria-controls="guide" aria-expanded={false} onClick={() => setChatOpen(true)}>
              Ask the guide
            </button>
          )}
        />
      </div>
      <aside
        id="guide"
        aria-label="ClosedSnow Guide"
        className={`storm ${chatOpen ? "flex" : "hidden"} fixed inset-y-0 right-0 z-50 w-full flex-col border-l border-storm-border bg-storm-panel text-storm-text shadow-panel sm:w-[400px] xl:static xl:z-auto xl:flex-none xl:shadow-none`}
      >
        <ChatPanel onClose={() => setChatOpen(false)} onMapActions={(actions) => actions.forEach((action) => map.current?.apply(action))} />
      </aside>
    </div>
  );
}
