import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./styles/uswds.scss";
import "./styles/globals.css";
import LowPowerSync from "./components/LowPowerSync";
import RadarMap from "./components/RadarMap";

// Vite cannot bundle MapLibre's inline worker, so load the standalone one as a hashed asset.
maplibregl.setWorkerUrl(workerUrl);

// Separate entry from the home page (web/radar/index.html): the radar UI uses USWDS and its own
// dark design tokens, which must not share a stylesheet with the Tailwind home page.
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <LowPowerSync />
    <RadarMap />
  </StrictMode>,
);
