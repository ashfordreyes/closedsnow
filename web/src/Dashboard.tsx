import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import "./map.css";
import LowPowerSync from "./components/LowPowerSync";
import RadarMap from "./components/RadarMap";

// Storm Watch: the plan-view radar map ported from the old tropopoint map (ADR-0032, ADR-0034).
// Vite cannot bundle MapLibre's inline worker, so load the standalone one as a hashed asset.
maplibregl.setWorkerUrl(workerUrl);

export default function StormWatch() {
  return (
    <>
      <LowPowerSync />
      <RadarMap />
    </>
  );
}
