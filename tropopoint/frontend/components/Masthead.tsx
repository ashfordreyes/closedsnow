"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import SettingsDialog from "./SettingsDialog";
import { api } from "../lib/api";
import { formatAge, freshness, useDataAges, type Freshness } from "../lib/data-age";
import { useSelection, withSelection } from "../lib/selection";

const REFRESH_MS = 60_000;
/** Ages are computed against the clock, so they must keep ticking between data fetches. */
const AGE_TICK_MS = 30_000;
const TIER_TEXT: Record<Freshness, string> = { current: "Current", delayed: "Delayed", stale: "Out of date", info: "" };
const SERVICE_LABELS = {
  frontend: "Web app",
  backend: "Radar backend",
  radar_archive: "NOAA radar archive (AWS)",
  goes_archive: "NOAA GOES archive (AWS)",
  cache: "Radar cache",
  nws_warnings: "NWS warning feed",
  nws_watches: "NWS watch-zone feed",
} as const;

type ServiceId = keyof typeof SERVICE_LABELS;
type BackendServiceId = Exclude<ServiceId, "frontend">;
type ServiceStatus = { status: "ok" | "degraded"; cache_label?: string; services: Partial<Record<BackendServiceId, boolean | null>> };

/** What the one status request told us. Reaching `/v1/status` *is* the browser's backend
 *  health probe, so a failed request is itself a backend verdict rather than an absence of
 *  information. Every dependency below the backend is checked by the backend, so those
 *  stay unknown when it cannot answer. */
type Probe =
  | { kind: "checking" }
  | { kind: "reported"; status: ServiceStatus }
  | { kind: "unreachable" };

/** The views that share a radar selection, in navigation order. */
const VIEWS = [
  { id: "radar", href: "/", label: "Plan view" },
  { id: "3d", href: "/3d", label: "3D volume" },
  { id: "cross-section", href: "/cross-section", label: "Cross section" },
] as const;

export default function Masthead({ active, onRefresh }: {
  active: "radar" | "3d" | "cross-section" | "notes" | null;
  onRefresh?: () => void;
}) {
  const selection = useSelection();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [refreshSeconds, setRefreshSeconds] = useState<number | null>(onRefresh ? REFRESH_MS / 1000 : null);
  const [probe, setProbe] = useState<Probe>({ kind: "checking" });
  const ages = useDataAges();
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (ages.length === 0) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), AGE_TICK_MS);
    return () => window.clearInterval(timer);
  }, [ages.length]);
  const rows = ages.map((entry) => ({ entry, ...freshness(entry, nowMs) }));
  // Sources with no cadence show their age but never judge it, so they do not drive the summary.
  const judged = rows.filter((row) => row.tier !== "info");
  const worst = judged.reduce<(typeof rows)[number] | null>((top, row) => (top === null || row.ratio > top.ratio ? row : top), null);
  const refreshRef = useRef(onRefresh);
  refreshRef.current = onRefresh;
  const refreshEnabled = Boolean(onRefresh);

  useEffect(() => {
    if (!refreshEnabled) {
      setRefreshSeconds(null);
      return;
    }
    let nextRefresh = Date.now() + REFRESH_MS;
    setRefreshSeconds(REFRESH_MS / 1000);
    const timer = window.setInterval(() => {
      const now = Date.now();
      if (now >= nextRefresh) {
        refreshRef.current?.();
        nextRefresh = now + REFRESH_MS;
      }
      setRefreshSeconds(Math.max(0, Math.ceil((nextRefresh - now) / 1000)));
    }, 250);
    return () => window.clearInterval(timer);
  }, [refreshEnabled]);

  useEffect(() => {
    let cancelled = false;
    async function checkServices() {
      let next: Probe;
      try {
        const response = await fetch(`${api}/v1/status`, { cache: "no-store" });
        next = response.ok ? { kind: "reported", status: await response.json() as ServiceStatus }
          : { kind: "unreachable" };
      } catch {
        next = { kind: "unreachable" };
      }
      if (!cancelled) setProbe(next);
    }
    checkServices();
    const timer = window.setInterval(() => { if (!document.hidden) void checkServices(); }, REFRESH_MS);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  const reported = probe.kind === "reported" ? probe.status : null;
  const services: { id: ServiceId; label: string; working: boolean | null }[] = [
    { id: "frontend", label: SERVICE_LABELS.frontend, working: true },
    ...Object.entries(SERVICE_LABELS).filter(([id]) => id !== "frontend").map(([id, label]) => ({
      id: id as ServiceId,
      label: id === "cache" && reported?.cache_label ? reported.cache_label : label,
      // An unreachable backend is a fact about the backend row alone; the dependencies it
      // would have reported on stay unknown.
      working: reported ? reported.services[id as BackendServiceId] ?? null
        : id === "backend" && probe.kind === "unreachable" ? false
        : null,
    })),
  ];
  // Derived from the same rows the menu shows, so the summary can never claim a state that
  // nothing in the list accounts for.
  const systemState = probe.kind === "checking" ? "checking"
    : services.some((service) => service.working === false) ? "degraded"
    : services.some((service) => service.working == null) ? "unknown"
    : "ok";

  const systemText = systemState === "checking" ? "Checking" : systemState === "ok" ? "Online" : systemState === "unknown" ? "Unknown" : "Degraded";

  return (
    <>
    <a className="usa-skipnav" href="#main-content">Skip to main content</a>
    <header className="masthead">
      <a className="site-title" href="/">Tropopoint</a>
      <nav aria-label="Primary">
        <ul>
          {VIEWS.map((view) => (
            <li key={view.id}>
              <Link className={active === view.id ? "usa-current" : undefined} aria-current={active === view.id ? "page" : undefined}
                href={withSelection(view.href, selection)}>{view.label}</Link>
            </li>
          ))}
          <li><Link className={active === "notes" ? "usa-current" : undefined} aria-current={active === "notes" ? "page" : undefined} href="/data-notes">Technical notes</Link></li>
        </ul>
      </nav>
      <details className="system-state">
        <summary className="system-summary">
          <i data-state={systemState === "unknown" ? "checking" : systemState} aria-hidden="true" />System {systemText.toLowerCase()}
          {worst && <><span aria-hidden="true">·</span><i data-state={worst.tier} aria-hidden="true" />{worst.tier === "current" ? "Data current" : `Data ${formatAge(worst.ageS)} old`}</>}
          {refreshSeconds != null && <><span aria-hidden="true">·</span><span className="system-refresh">Refresh in {refreshSeconds} s</span></>}
        </summary>
        <div className="system-menu" aria-label="Service status">
          <h2 className="system-menu-heading">Service status</h2>
          <ul>
            {services.map((service) => (
              <li key={service.id}>
                <i data-state={service.working == null ? "checking" : service.working ? "ok" : "degraded"} aria-hidden="true" />
                <span>{service.label}</span>
                <b>{service.working == null ? probe.kind === "checking" ? "Checking" : "Unknown" : service.working ? "Working" : "Unavailable"}</b>
              </li>
            ))}
          </ul>
          {rows.length > 0 && (
            <>
              <h2 className="system-menu-heading">Data freshness</h2>
              <ul>
                {rows.map(({ entry, tier, ageS }) => (
                  <li key={entry.id} title={new Date(entry.observedAt).toUTCString()}>
                    <i data-state={tier} aria-hidden="true" />
                    <span>{entry.label}{entry.note && <small>{entry.note}</small>}</span>
                    <b>{entry.display ?? `${formatAge(ageS)} ago`}{TIER_TEXT[tier] && ` · ${TIER_TEXT[tier]}`}</b>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </details>
      <button type="button" className="usa-button usa-button--outline usa-button--inverse settings-button" onClick={() => setSettingsOpen(true)}>
        <svg aria-hidden="true" viewBox="0 0 24 24"><path fillRule="evenodd" d="M10.25 3.89L10.54 1.1A11 11 0 0 1 13.46 1.1L13.75 3.89A8.3 8.3 0 0 1 16.5 5.03L18.67 3.26A11 11 0 0 1 20.74 5.33L18.97 7.5A8.3 8.3 0 0 1 20.11 10.25L22.9 10.54A11 11 0 0 1 22.9 13.46L20.11 13.75A8.3 8.3 0 0 1 18.97 16.5L20.74 18.67A11 11 0 0 1 18.67 20.74L16.5 18.97A8.3 8.3 0 0 1 13.75 20.11L13.46 22.9A11 11 0 0 1 10.54 22.9L10.25 20.11A8.3 8.3 0 0 1 7.5 18.97L5.33 20.74A11 11 0 0 1 3.26 18.67L5.03 16.5A8.3 8.3 0 0 1 3.89 13.75L1.1 13.46A11 11 0 0 1 1.1 10.54L3.89 10.25A8.3 8.3 0 0 1 5.03 7.5L3.26 5.33A11 11 0 0 1 5.33 3.26L7.5 5.03A8.3 8.3 0 0 1 10.25 3.89ZM12 8.5a3.5 3.5 0 1 0 0 7a3.5 3.5 0 1 0 0 -7Z" /></svg>
        Settings
      </button>
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </header>
    </>
  );
}
