"use client";

import { useEffect, useRef, useState } from "react";
import FeatureProgress, { type FeatureProgressState } from "../../components/FeatureProgress";
import Masthead from "../../components/Masthead";
import ProductLegend from "../../components/ProductLegend";
import RangeField from "../../components/RangeField";
import SiteFooter from "../../components/SiteFooter";
import StatusMessage from "../../components/StatusMessage";
import StationCombobox from "../../components/StationCombobox";
import RadarCrossSection from "../../components/RadarCrossSection";
import { api, responseError, type CrossSectionMetadata, type ProductInfo, type Station } from "../../lib/api";
import { RADAR_CADENCE_S, useReportDataAge } from "../../lib/data-age";
import { usePageTitle } from "../../lib/page-title";
import { publishSelection, readSelectionParams } from "../../lib/selection";
import { formatDistance, useUnits } from "../../lib/units";

const CROSS_STEPS = ["Fetch latest volume", "Render slice", "Decode image"] as const;

async function decodedObjectUrl(blob: Blob): Promise<string> {
  const url = URL.createObjectURL(blob);
  const image = new Image();
  image.src = url;
  try {
    await image.decode();
    return url;
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  }
}

export default function CrossSectionPage() {
  const frameTicket = useRef(0);
  const sliceTicket = useRef(0);
  const activeUrl = useRef<string | null>(null);
  const frameStation = useRef<string | null>(null);
  const [units] = useUnits();
  const [stations, setStations] = useState<Station[]>([]);
  const [station, setStation] = useState<Station | null>(null);
  const [product, setProduct] = useState("reflectivity");
  const [products, setProducts] = useState<ProductInfo[]>([]);
  const [azimuthDeg, setAzimuthDeg] = useState(0);
  const [rangeKm, setRangeKm] = useState(50);
  const [requestedAzimuth, setRequestedAzimuth] = useState(0);
  const [requestedRange, setRequestedRange] = useState(50);
  const [frame, setFrame] = useState<string | null>(null);
  const [metadata, setMetadata] = useState<CrossSectionMetadata | null>(null);
  useReportDataAge("radar", metadata ? { label: `Radar volume · ${metadata.station.id}`, observedAt: metadata.observed_at, cadenceS: RADAR_CADENCE_S } : null);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [progress, setProgress] = useState<FeatureProgressState | null>(null);
  const initial = useRef<{ station?: string; product?: string; azimuth?: string; range?: string } | null>(null);
  if (initial.current === null && typeof window !== "undefined") {
    const params = new URLSearchParams(window.location.search);
    const selection = readSelectionParams();
    initial.current = { station: selection.station ?? undefined, product: selection.product ?? undefined, azimuth: params.get("azimuth") ?? undefined, range: params.get("range") ?? undefined };
  }

  useEffect(() => () => { if (activeUrl.current) URL.revokeObjectURL(activeUrl.current); }, []);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`${api}/v1/stations`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(await responseError(response, "Station catalog is unavailable"));
        return response.json() as Promise<Station[]>;
      })
      .then((loaded) => {
        setStations(loaded);
        const saved = initial.current;
        const match = saved?.station ? loaded.find((item) => item.id === saved.station?.toUpperCase()) : undefined;
        if (match) setStation(match);
        if (saved?.product) setProduct(saved.product);
        if (saved?.azimuth) setAzimuthDeg(((Number(saved.azimuth) % 360) + 360) % 360);
        if (saved?.range) setRangeKm(Number(saved.range));
      })
      .catch((caught) => { if (!controller.signal.aborted) setError(caught instanceof Error ? caught.message : "Station catalog is unavailable."); });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => { setRequestedAzimuth(azimuthDeg); setRequestedRange(rangeKm); }, 250);
    return () => window.clearTimeout(timer);
  }, [azimuthDeg, rangeKm]);
  useEffect(() => {
    if (!station) return;
    publishSelection({ station: station.id, product });
    const params = new URLSearchParams(window.location.search);
    params.set("station", station.id); params.set("product", product); params.set("azimuth", String(Math.round(azimuthDeg))); params.set("range", String(Math.round(rangeKm)));
    window.history.replaceState(null, "", `?${params.toString()}`);
  }, [station, product, azimuthDeg, rangeKm]);
  useEffect(() => {
    if (!station) { frameStation.current = null; if (activeUrl.current) { URL.revokeObjectURL(activeUrl.current); activeUrl.current = null; } setFrame(null); setMetadata(null); setImageUrl(null); return; }
    const ticket = ++frameTicket.current;
    const controller = new AbortController();
    setProgress({ label: "Loading cross section", steps: CROSS_STEPS, activeStep: 0 });
    setError("");
    // A different station must not continue to display a slice whose axes identify the old one.
    if (frameStation.current !== station.id) {
      setFrame(null); setMetadata(null); setImageUrl(null);
      if (activeUrl.current) { URL.revokeObjectURL(activeUrl.current); activeUrl.current = null; }
    }
    (async () => {
      try {
        const response = await fetch(`${api}/v1/radars/${station.id}/latest`, { signal: controller.signal });
        if (!response.ok) throw new Error(await responseError(response, "Radar data is unavailable"));
        const latest: { frame: string; products: ProductInfo[] } = await response.json();
        if (ticket !== frameTicket.current) return;
        frameStation.current = station.id;
        setProducts(latest.products); setFrame(latest.frame);
      } catch (caught) {
        if (!controller.signal.aborted && ticket === frameTicket.current) {
          setError(caught instanceof Error ? caught.message : "Radar data is unavailable.");
          setProgress(null);
        }
      }
    })();
    return () => controller.abort();
  }, [station, refreshKey]);
  useEffect(() => {
    if (!station || !frame) return;
    const ticket = ++sliceTicket.current;
    const controller = new AbortController();
    setProgress({ label: "Loading cross section", steps: CROSS_STEPS, activeStep: 1 });
    setError("");
    const path = `${api}/v1/radars/${station.id}/frames/${frame}/products/${product}`;
    const query = `azimuth_deg=${requestedAzimuth}&range_km=${requestedRange}`;
    (async () => {
      let pendingUrl: string | null = null;
      try {
        const [metaResponse, pngResponse] = await Promise.all([
          fetch(`${path}/cross-section?${query}`, { signal: controller.signal }),
          fetch(`${path}/cross-section.png?${query}`, { signal: controller.signal }),
        ]);
        if (!metaResponse.ok) throw new Error(await responseError(metaResponse, `${products.find((item) => item.id === product)?.label ?? product} not available in the current volume.`));
        if (!pngResponse.ok) throw new Error(await responseError(pngResponse, "Cross section image is unavailable"));
        const [nextMetadata, blob] = await Promise.all([metaResponse.json() as Promise<CrossSectionMetadata>, pngResponse.blob()]);
        if (ticket !== sliceTicket.current) return;
        setProgress({ label: "Loading cross section", steps: CROSS_STEPS, activeStep: 2 });
        pendingUrl = await decodedObjectUrl(blob);
        if (ticket !== sliceTicket.current) { URL.revokeObjectURL(pendingUrl); return; }
        const previous = activeUrl.current;
        activeUrl.current = pendingUrl;
        setMetadata(nextMetadata); setImageUrl(pendingUrl);
        if (previous) URL.revokeObjectURL(previous);
      } catch (caught) {
        if (pendingUrl) URL.revokeObjectURL(pendingUrl);
        if (!controller.signal.aborted && ticket === sliceTicket.current) setError(caught instanceof Error ? caught.message : "Cross section is unavailable.");
      } finally {
        if (ticket === sliceTicket.current) setProgress(null);
      }
    })();
    return () => controller.abort();
  }, [station, frame, product, requestedAzimuth, requestedRange]);
  const status = error || (!station ? "No site selected." : "");
  const productLabel = products.find((item) => item.id === product)?.label;
  usePageTitle("Cross section", station ? `${station.id}${productLabel ? ` ${productLabel}` : ""}` : null);
  return (
    <main className={`radar-console${progress ? " progress-active" : ""}`}>
      <Masthead active="cross-section" onRefresh={station ? () => setRefreshKey((current) => current + 1) : undefined} />
      <div className="cross-section-canvas" aria-label="Radar cross section">{metadata && imageUrl ? <RadarCrossSection metadata={metadata} imageUrl={imageUrl} unitSystem={units} /> : <div className="volume-placeholder" />}</div>
      <aside className="readout" id="main-content" tabIndex={-1} aria-labelledby="readout-title-cross-section">
        <div className="panel-kicker">{station?.id ?? "Cross section"}</div>
        <h1 id="readout-title-cross-section">{station ? station.name : "No site"}</h1>
        <StationCombobox stations={stations} value={station} onSelect={setStation} disabled={Boolean(progress)} />
        {status && <StatusMessage variant={error ? "error" : "info"}>{status}</StatusMessage>}
        {station && <>
          <label className="usa-label panel-label" htmlFor="cross-product">Product</label>
          <select className="usa-select" id="cross-product" value={product} disabled={!frame} onChange={(event) => setProduct(event.target.value)}>
            {products.map((choice) => <option key={choice.id} value={choice.id}>{choice.label}</option>)}
          </select>
          <RangeField label="Azimuth" valueText={`${Math.round(azimuthDeg)}°`} value={azimuthDeg} min={0} max={359} step={1} onChange={setAzimuthDeg} />
          <RangeField label="Range" valueText={formatDistance(rangeKm * 1000, units)} value={rangeKm} min={10} max={230} step={5} onChange={setRangeKm} />
        </>}
      </aside>
      <div className="map-footer"><ProductLegend product={metadata?.product} /><SiteFooter source="NOAA NEXRAD Level II" /></div>
      <FeatureProgress progress={progress} />
    </main>
  );
}
