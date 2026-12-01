"use client";

import { useEffect, useRef, useState } from "react";
import Masthead from "../../components/Masthead";
import ProductLegend from "../../components/ProductLegend";
import StationCombobox from "../../components/StationCombobox";
import ControlGroup from "../../components/ControlGroup";
import FeatureProgress, { type FeatureProgressState } from "../../components/FeatureProgress";
import RangeField from "../../components/RangeField";
import SiteFooter from "../../components/SiteFooter";
import StatusMessage from "../../components/StatusMessage";
import RadarVolume3D, { type DisplayMode } from "../../components/RadarVolume3D";
import AltitudeReference from "../../components/AltitudeReference";
import { api, responseError, sweepLabel, type ProductInfo, type Station, type VolumeMetadata } from "../../lib/api";
import { RADAR_CADENCE_S, useReportDataAge } from "../../lib/data-age";
import { usePageTitle } from "../../lib/page-title";
import { publishSelection, readSelectionParams } from "../../lib/selection";
import { formatDistance, useUnits } from "../../lib/units";
import { nominalElevation } from "../../lib/volume-fill";

type Volume = { metadata: VolumeMetadata; buffer: ArrayBuffer };

export default function Volume3DPage() {
  const ticket = useRef(0);
  const selectionKey = useRef("");
  const [units] = useUnits();

  const [stations, setStations] = useState<Station[]>([]);
  const [station, setStation] = useState<Station | null>(null);
  const [product, setProduct] = useState("reflectivity");
  const [products, setProducts] = useState<ProductInfo[]>([]);
  const [volume, setVolume] = useState<Volume | null>(null);
  const [loading, setLoading] = useState(false);
  const [scenePending, setScenePending] = useState(false);
  const [error, setError] = useState("");

  const [displayMode, setDisplayMode] = useState<DisplayMode>("shaded");
  const [exaggeration, setExaggeration] = useState(4);
  const [floorValue, setFloorValue] = useState(0);
  const [speckle, setSpeckle] = useState(0);
  const [minRangeKm, setMinRangeKm] = useState(0);
  const [opacity, setOpacity] = useState(0.92);
  const [fillGaps, setFillGaps] = useState(false);
  const [visibleSweeps, setVisibleSweeps] = useState<Record<string, boolean>>({});
  const [refreshKey, setRefreshKey] = useState(0);
  useReportDataAge("radar", volume ? { label: `Radar volume · ${volume.metadata.station.id}`, observedAt: volume.metadata.observed_at, cadenceS: RADAR_CADENCE_S } : null);

  // Deep-link params are read once on mount (native History API, so no Suspense boundary
  // is needed just to parse the query string) and written back whenever the selection
  // changes, without a full navigation.
  const initial = useRef<{ station?: string; product?: string } | null>(null);
  if (initial.current === null && typeof window !== "undefined") {
    const params = readSelectionParams();
    initial.current = { station: params.station ?? undefined, product: params.product ?? undefined };
  }

  useEffect(() => {
    let cancelled = false;
    fetch(`${api}/v1/stations`)
      .then(async (response) => {
        if (!response.ok) throw new Error(await responseError(response, "Station catalog is unavailable"));
        return response.json() as Promise<Station[]>;
      })
      .then((loaded) => {
        if (cancelled) return;
        setStations(loaded);
        const wanted = initial.current?.station?.toUpperCase();
        const match = wanted ? loaded.find((item) => item.id === wanted) : undefined;
        if (match) setStation(match);
        if (initial.current?.product) setProduct(initial.current.product);
      })
      .catch((caught) => { if (!cancelled) setError(caught instanceof Error ? caught.message : "Station catalog is unavailable."); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!station) return;
    publishSelection({ station: station.id, product });
    const params = new URLSearchParams(window.location.search);
    params.set("station", station.id);
    params.set("product", product);
    window.history.replaceState(null, "", `?${params.toString()}`);
  }, [station, product]);

  useEffect(() => {
    if (!station) { setVolume(null); return; }
    const mine = ++ticket.current;
    const nextSelectionKey = `${station.id}:${product}`;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    (async () => {
      try {
        const latestResponse = await fetch(`${api}/v1/radars/${station.id}/latest`, { signal: controller.signal });
        if (!latestResponse.ok) throw new Error(await responseError(latestResponse, "Radar data is unavailable"));
        const latest: { frame: string; products: ProductInfo[] } = await latestResponse.json();
        if (mine === ticket.current) setProducts(latest.products);

        // Both depend only on the frame id, so they overlap instead of queueing — the
        // binary payload is the long pole and no longer waits on the metadata round trip.
        const volumePath = `${api}/v1/radars/${station.id}/frames/${latest.frame}/products/${product}`;
        const [metaResponse, binResponse] = await Promise.all([
          fetch(`${volumePath}/volume`, { signal: controller.signal }),
          fetch(`${volumePath}/volume.bin`, { signal: controller.signal }),
        ]);
        const productLabel = latest.products.find((item) => item.id === product)?.label ?? product;
        if (!metaResponse.ok) throw new Error(await responseError(metaResponse, `${productLabel} not available in the current volume.`));
        if (!binResponse.ok) throw new Error(await responseError(binResponse, "Volume data is unavailable"));
        const [metadata, buffer]: [VolumeMetadata, ArrayBuffer] = await Promise.all([metaResponse.json(), binResponse.arrayBuffer()]);

        if (mine !== ticket.current) return;
        setScenePending(true);
        setVolume({ metadata, buffer });
        const initializeControls = selectionKey.current !== nextSelectionKey;
        selectionKey.current = nextSelectionKey;
        if (initializeControls) {
          const lowest = metadata.sweeps.reduce((current, sweep) => (
            nominalElevation(sweep) < nominalElevation(current) ? sweep : current
          ));
          // Pass a complete value instead of mutating a captured flag inside an updater.
          // React deliberately invokes updater functions twice in development to expose
          // impurity; the prior implementation therefore selected no sweep on its second
          // call.
          setVisibleSweeps(Object.fromEntries(metadata.sweeps.map((sweep) => [sweep.id, sweep.id === lowest.id])));
        } else {
          setVisibleSweeps((current) => Object.fromEntries(metadata.sweeps.map((sweep) => [sweep.id, current[sweep.id] ?? false])));
        }
        if (initializeControls) {
          setFloorValue(metadata.value_min);
          setSpeckle(0);
          setMinRangeKm(0);
        }
      } catch (caught) {
        if (controller.signal.aborted || mine !== ticket.current) return;
        setError(caught instanceof Error ? caught.message : "Volume data is unavailable.");
        setVolume(null);
        setScenePending(false);
      } finally {
        if (mine === ticket.current) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, [station, product, refreshKey]);

  const status = error || (loading || scenePending ? "Fetching volume…" : station ? "" : "No site selected.");
  const productLabel = products.find((item) => item.id === product)?.label;
  usePageTitle("3D volume", station ? `${station.id}${productLabel ? ` ${productLabel}` : ""}` : null);
  const visibleSweepCount = volume?.metadata.sweeps.filter((sweep) => visibleSweeps[sweep.id] !== false).length ?? 0;
  const visibleElevationCount = volume ? new Set(volume.metadata.sweeps.filter((sweep) => visibleSweeps[sweep.id] !== false).map(nominalElevation)).size : 0;
  const progress: FeatureProgressState | null = loading
    ? { label: "Loading 3D volume", steps: ["Fetch latest volume", "Download volume", "Build scene"], activeStep: 1 }
    : scenePending ? { label: "Loading 3D volume", steps: ["Fetch latest volume", "Download volume", "Build scene"], activeStep: 2 }
      : null;
  const adjustmentSummary = volume && floorValue === volume.metadata.value_min && speckle === 0 && minRangeKm === 0
    ? "None"
    : [
        volume && floorValue !== volume.metadata.value_min ? `≥ ${floorValue} ${volume.metadata.product.unit}` : null,
        speckle > 0 ? `despeckle ${speckle}` : null,
        minRangeKm > 0 ? `≥ ${formatDistance(minRangeKm * 1000, units)}` : null,
      ].filter(Boolean).join(" · ");

  return (
    <main className={`radar-console${progress ? " progress-active" : ""}`}>
      <Masthead active="3d" onRefresh={station ? () => setRefreshKey((current) => current + 1) : undefined} />
      <div className="volume-canvas" aria-label="3D radar volume">
        {volume
          ? <RadarVolume3D key={`${volume.metadata.frame}:${volume.metadata.product.id}`} metadata={volume.metadata} buffer={volume.buffer} displayMode={displayMode} exaggeration={exaggeration} floorValue={floorValue} speckle={speckle} minRangeKm={minRangeKm} opacity={opacity} visibleSweeps={visibleSweeps} unitSystem={units} fillGaps={fillGaps} onFirstFrame={() => setScenePending(false)} />
          : <div className="volume-placeholder" />}
      </div>
      <aside className="readout" id="main-content" tabIndex={-1} aria-labelledby="readout-title-3d">
        <div className="panel-kicker">{station?.id ?? "3D volume"}</div>
        <h1 id="readout-title-3d">{station ? station.name : "No site"}</h1>
        <StationCombobox stations={stations} value={station} onSelect={setStation} disabled={loading} />
        {status && <StatusMessage variant={error ? "error" : "info"}>{status}</StatusMessage>}
        {station && (
          <>
            <label className="usa-label panel-label" htmlFor="volume-product">Product</label>
            <select className="usa-select" id="volume-product" value={product} disabled={loading} onChange={(event) => setProduct(event.target.value)}>
              {products.map((choice) => <option key={choice.id} value={choice.id}>{choice.label}</option>)}
            </select>
            <fieldset className="usa-fieldset">
              <legend className="usa-legend panel-label">Render</legend>
              <ul className="usa-button-group usa-button-group--segmented">
                {(["shaded", "wireframe", "points"] as const).map((mode) => (
                  <li key={mode} className="usa-button-group__item">
                    <button type="button" aria-pressed={displayMode === mode}
                      className={`usa-button${displayMode === mode ? "" : " usa-button--outline usa-button--inverse"}`}
                      onClick={() => setDisplayMode(mode)}>{mode === "shaded" ? "Shaded" : mode === "wireframe" ? "Wireframe" : "Points"}</button>
                  </li>
                ))}
              </ul>
            </fieldset>
            {volume && (
              <>
                <ControlGroup name="Elevations" summary={`${visibleSweepCount} of ${volume.metadata.sweeps.length}`}>
                  <fieldset className="usa-fieldset">
                    <legend className="usa-sr-only">Elevations</legend>
                    {volume.metadata.sweeps.map((sweep) => (
                      <div key={sweep.id} className="usa-checkbox">
                        <input className="usa-checkbox__input" id={`sweep-${sweep.id}`} type="checkbox"
                          checked={visibleSweeps[sweep.id] !== false}
                          onChange={(event) => setVisibleSweeps((current) => ({ ...current, [sweep.id]: event.target.checked }))} />
                        <label className="usa-checkbox__label" htmlFor={`sweep-${sweep.id}`}>
                          {sweepLabel({ elevation_deg: sweep.elevation_deg, mode: sweep.mode, range_max_m: sweep.range_start_m + sweep.range_step_m * (sweep.range_count - 1) }, units)}
                        </label>
                      </div>
                    ))}
                  </fieldset>
                </ControlGroup>
                <ControlGroup name="Rendering" summary={`${exaggeration.toFixed(0)}× · ${Math.round(opacity * 100)}%${fillGaps ? " · interpolated" : ""}`}>
                  <RangeField label="Vertical exaggeration" valueText={`${exaggeration.toFixed(0)}×`} value={exaggeration} min={1} max={10} step={1} onChange={setExaggeration} />
                  <RangeField label="Opacity" valueText={`${Math.round(opacity * 100)}%`} value={opacity} min={0.1} max={1} step={0.05} onChange={setOpacity} />
                  <div className="usa-checkbox">
                    <input className="usa-checkbox__input" id="volume-fill" type="checkbox" checked={fillGaps} disabled={visibleElevationCount < 2} onChange={(event) => setFillGaps(event.target.checked)} />
                    <label className="usa-checkbox__label" htmlFor="volume-fill">Interpolate between elevations (≥ 2)</label>
                  </div>
                </ControlGroup>
                <ControlGroup name="Filters" summary={adjustmentSummary}>
                  <RangeField label="Threshold" valueText={`${floorValue} ${volume.metadata.product.unit}`.trim()} value={floorValue} min={volume.metadata.value_min} max={volume.metadata.value_max} step={1} onChange={setFloorValue} />
                  <RangeField label="Despeckle (neighbors)" valueText={String(speckle)} value={speckle} min={0} max={8} step={1} onChange={setSpeckle} />
                  <RangeField label="Minimum range" valueText={formatDistance(minRangeKm * 1000, units)} value={minRangeKm} min={0} max={25} step={1} onChange={setMinRangeKm} />
                </ControlGroup>
              </>
            )}
          </>
        )}
      </aside>
      <div className="map-footer">
        {volume && <AltitudeReference metadata={volume.metadata} visibleSweeps={visibleSweeps} exaggeration={exaggeration} />}
        <ProductLegend product={volume?.metadata.product} />
        <SiteFooter source="NOAA NEXRAD Level II" />
      </div>
      <FeatureProgress progress={progress} />
    </main>
  );
}
