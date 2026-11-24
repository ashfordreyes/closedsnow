import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { ForecastHour } from "../data/types";
import { dayHour, degrees, formatTime } from "../lib/format";

// Hourly wet-bulb, base vs summit, with the snowmaking threshold as a band.
// Colors: USWDS primary blue and a validated orange (dataviz validator, light surface).
const SERIES = [
  { key: "baseWetBulbF", label: "Base", color: "var(--color-primary)" },
  { key: "summitWetBulbF", label: "Summit", color: "var(--color-summit)" },
] as const;

const W = 760;
const H = 300;
const M = { top: 16, right: 64, bottom: 36, left: 44 };
const PLOT_W = W - M.left - M.right;
const PLOT_H = H - M.top - M.bottom;
const TICK_STEP_F = 4;

export function ForecastChart({
  hours,
  thresholdF,
  timezone,
}: {
  hours: ForecastHour[];
  thresholdF: number;
  timezone: string;
}) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [active, setActive] = useState<number | null>(null);

  const values = hours.flatMap((h) => [h.baseWetBulbF, h.summitWetBulbF]).concat(thresholdF);
  const yMin = Math.floor((Math.min(...values) - 1) / TICK_STEP_F) * TICK_STEP_F;
  const yMax = Math.ceil((Math.max(...values) + 1) / TICK_STEP_F) * TICK_STEP_F;
  const x = (i: number) => M.left + (hours.length > 1 ? (i / (hours.length - 1)) * PLOT_W : 0);
  const y = (f: number) => M.top + ((yMax - f) / (yMax - yMin)) * PLOT_H;
  const yTicks = Array.from({ length: (yMax - yMin) / TICK_STEP_F + 1 }, (_, i) => yMin + i * TICK_STEP_F);
  const localHour = (iso: string) => Number(formatTime(iso, timezone, { hour: "numeric", hourCycle: "h23" }));
  const xTicks = hours.map((h, i) => ({ i, hour: localHour(h.time) })).filter((t) => t.hour % 6 === 0);

  function onPointerMove(e: PointerEvent<SVGSVGElement>) {
    const rect = svgRef.current!.getBoundingClientRect();
    const svgX = ((e.clientX - rect.left) / rect.width) * W;
    const i = Math.round(((svgX - M.left) / PLOT_W) * (hours.length - 1));
    setActive(Math.min(Math.max(i, 0), hours.length - 1));
  }

  function onKeyDown(e: KeyboardEvent<SVGSVGElement>) {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    setActive((a) => Math.min(Math.max((a ?? 0) + step, 0), hours.length - 1));
  }

  const activeHour = active === null ? null : hours[active];

  return (
    <figure className="m-0">
      <figcaption className="mb-3 flex flex-wrap items-center gap-x-6 gap-y-1 text-sm text-base-darker">
        {SERIES.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-2">
            <svg width="20" height="4" aria-hidden="true">
              <line x1="0" y1="2" x2="20" y2="2" stroke={s.color} strokeWidth="2" />
            </svg>
            {s.label} wet-bulb
          </span>
        ))}
        <span className="inline-flex items-center gap-2">
          <span aria-hidden="true" className="inline-block h-3 w-5 bg-primary-lighter" />
          Cold enough to make snow (at or below {degrees(thresholdF)})
        </span>
      </figcaption>
      {/* Below ~600px the chart scrolls sideways instead of shrinking its labels. */}
      <div className="overflow-x-auto">
      <div className="relative min-w-[600px]">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${W} ${H}`}
          className="h-auto w-full touch-pan-y select-none"
          role="img"
          aria-label={`Hourly wet-bulb forecast for the next ${hours.length} hours. Use left and right arrow keys to read values. The same data is in the table below.`}
          tabIndex={0}
          onPointerMove={onPointerMove}
          onPointerLeave={() => setActive(null)}
          onKeyDown={onKeyDown}
          onFocus={() => setActive((a) => a ?? 0)}
          onBlur={() => setActive(null)}
        >
          <rect x={M.left} y={y(thresholdF)} width={PLOT_W} height={y(yMin) - y(thresholdF)} fill="var(--color-primary-lighter)" />
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={M.left} x2={M.left + PLOT_W} y1={y(t)} y2={y(t)} stroke="var(--color-base-lighter)" strokeWidth="1" />
              <text x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end" fontSize="12" fill="var(--color-base-dark)">
                {t}°
              </text>
            </g>
          ))}
          <line
            x1={M.left}
            x2={M.left + PLOT_W}
            y1={y(thresholdF)}
            y2={y(thresholdF)}
            stroke="var(--color-primary-dark)"
            strokeWidth="1"
            strokeDasharray="4 3"
          />
          {xTicks.map(({ i, hour }) => (
            <g key={i}>
              {hour === 0 && (
                <line x1={x(i)} x2={x(i)} y1={M.top} y2={M.top + PLOT_H} stroke="var(--color-base-light)" strokeWidth="1" />
              )}
              <text x={x(i)} y={H - 12} textAnchor="middle" fontSize="12" fontWeight={hour === 0 ? 700 : 400} fill="var(--color-base-dark)">
                {hour === 0 ? formatTime(hours[i].time, timezone, { weekday: "short" }) : formatTime(hours[i].time, timezone, { hour: "numeric" })}
              </text>
            </g>
          ))}
          {SERIES.map((s) => {
            const last = hours[hours.length - 1][s.key];
            return (
              <g key={s.key}>
                <polyline
                  points={hours.map((h, i) => `${x(i)},${y(h[s.key])}`).join(" ")}
                  fill="none"
                  stroke={s.color}
                  strokeWidth="2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                <text x={W - M.right + 8} y={y(last)} dy="0.32em" fontSize="12" fill="var(--color-ink)">
                  {s.label}
                </text>
              </g>
            );
          })}
          {active !== null && (
            <g pointerEvents="none">
              <line x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + PLOT_H} stroke="var(--color-base-dark)" strokeWidth="1" />
              {SERIES.map((s) => (
                <circle key={s.key} cx={x(active)} cy={y(hours[active][s.key])} r="4" fill={s.color} stroke="white" strokeWidth="2" />
              ))}
            </g>
          )}
          <rect x={M.left} y={M.top} width={PLOT_W} height={PLOT_H} fill="transparent" />
        </svg>
        {activeHour && (
          <div
            className="pointer-events-none absolute top-2 rounded border border-base-lighter bg-white px-3 py-2 text-sm shadow-md"
            style={{
              left: `${(x(active!) / W) * 100}%`,
              transform: active! > hours.length / 2 ? "translateX(calc(-100% - 12px))" : "translateX(12px)",
            }}
            aria-live="polite"
          >
            <div className="mb-1 text-base-dark">{dayHour(activeHour.time, timezone)}</div>
            {SERIES.map((s) => (
              <div key={s.key} className="flex items-center gap-2 whitespace-nowrap">
                <svg width="12" height="4" aria-hidden="true">
                  <line x1="0" y1="2" x2="12" y2="2" stroke={s.color} strokeWidth="2" />
                </svg>
                <strong>{degrees(activeHour[s.key])}</strong>
                <span className="text-base-dark">{s.label}</span>
              </div>
            ))}
          </div>
        )}
      </div>
      </div>
    </figure>
  );
}
