import { useParams } from "react-router";
import { useJson } from "../data/api";
import type { Forecast, Resort, SensorReading } from "../data/types";
import { Alert } from "../components/Alert";
import { SummaryBox } from "../components/SummaryBox";
import { ForecastChart } from "../components/ForecastChart";
import { qualifies, snowmakingWindows } from "../lib/snowmaking";
import { dayHour, degrees, fullDateTime } from "../lib/format";
import { NotFoundPage } from "./NotFoundPage";

// The resort template: everything here comes from the resort record and its forecast file.
export function ResortPage() {
  const { slug = "" } = useParams();
  const resorts = useJson<Resort[]>("/data/resorts.json");

  if (resorts.status === "loading") return <p>Loading…</p>;
  if (resorts.status === "error") return <LoadError />;
  const resort = resorts.data.find((r) => r.slug === slug);
  if (!resort) return <NotFoundPage />;
  return <ResortForecast resort={resort} />;
}

function ResortForecast({ resort }: { resort: Resort }) {
  const forecast = useJson<Forecast>(`/data/${resort.slug}/forecast.json`);
  const tz = resort.timezone;

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-4xl">{resort.name}</h1>
        <p className="mt-1 text-lg text-base-dark">{resort.region} · Snowmaking forecast</p>
      </div>

      {forecast.status === "loading" && <p>Loading forecast…</p>}
      {forecast.status === "error" && <LoadError />}
      {forecast.status === "ok" && (
        <>
          {forecast.data.sample && (
            <Alert kind="warning" heading="Sample data">
              The forecast model isn't live yet. Everything on this page is made-up example data that shows how the page will
              look.
            </Alert>
          )}
          <Outlook forecast={forecast.data} resort={resort} />
          <Current forecast={forecast.data} tz={tz} />
          <section aria-labelledby="hourly-heading" className="space-y-4">
            <h2 id="hourly-heading" className="text-2xl">
              Next {forecast.data.hours.length} hours
            </h2>
            <ForecastChart hours={forecast.data.hours} thresholdF={resort.wetBulbThresholdF} timezone={tz} />
            <HourlyTable forecast={forecast.data} resort={resort} />
            <p className="text-sm text-base-dark">Issued {fullDateTime(forecast.data.issuedAt, tz)}.</p>
          </section>
        </>
      )}
    </div>
  );
}

function Outlook({ forecast, resort }: { forecast: Forecast; resort: Resort }) {
  const tz = resort.timezone;
  const windows = snowmakingWindows(forecast.hours, resort.wetBulbThresholdF);
  const total = windows.reduce((sum, w) => sum + w.hours, 0);
  const next = windows[0];

  return (
    <SummaryBox heading="Snowmaking outlook">
      {next ? (
        <>
          <p className="text-2xl font-bold">
            Next window: {dayHour(next.start, tz)} to {dayHour(next.end, tz)} ({next.hours} h)
          </p>
          <p className="mt-2">
            {total} of the next {forecast.hours.length} hours are cold enough to make snow, meaning a wet-bulb temperature at or
            below {degrees(resort.wetBulbThresholdF)} at both the base and the summit.
          </p>
          {windows.length > 1 && (
            <ul className="mt-2 list-disc pl-6">
              {windows.map((w) => (
                <li key={w.start}>
                  {dayHour(w.start, tz)} to {dayHour(w.end, tz)}: {w.hours} h
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p className="text-2xl font-bold">
          Too warm to make snow for the next {forecast.hours.length} hours (wet-bulb above {degrees(resort.wetBulbThresholdF)}).
        </p>
      )}
    </SummaryBox>
  );
}

function Current({ forecast, tz }: { forecast: Forecast; tz: string }) {
  const { base, summit, windMph, observedAt } = forecast.current;
  const inversion = summit.tempF > base.tempF;
  return (
    <section aria-labelledby="current-heading" className="space-y-4">
      <h2 id="current-heading" className="text-2xl">
        Right now
      </h2>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Reading title="Summit" r={summit} />
        <Reading title="Base" r={base} />
        <div className="rounded border border-base-lighter p-4">
          <h3 className="text-lg">Wind</h3>
          <p className="mt-2 text-3xl font-bold">{windMph} mph</p>
        </div>
      </div>
      {inversion && (
        <p>
          <strong>Inversion:</strong> the summit is warmer than the base, so cold air is pooling in the valley.
        </p>
      )}
      <p className="text-sm text-base-dark">Station reading at {fullDateTime(observedAt, tz)}.</p>
    </section>
  );
}

function Reading({ title, r }: { title: string; r: SensorReading }) {
  return (
    <div className="rounded border border-base-lighter p-4">
      <h3 className="text-lg">{title}</h3>
      <p className="mt-2 text-3xl font-bold">{degrees(r.wetBulbF)}</p>
      <p className="text-base-dark">wet-bulb</p>
      <dl className="mt-3 grid grid-cols-2 gap-1 text-sm">
        <dt className="text-base-dark">Temperature</dt>
        <dd>{degrees(r.tempF)}</dd>
        <dt className="text-base-dark">Humidity</dt>
        <dd>{r.humidityPct}%</dd>
      </dl>
    </div>
  );
}

function HourlyTable({ forecast, resort }: { forecast: Forecast; resort: Resort }) {
  return (
    <details className="rounded border border-base-lighter">
      <summary className="cursor-pointer px-4 py-3 font-bold text-primary">Show hourly table</summary>
      <div className="max-h-96 overflow-auto px-4 pb-4">
        <table className="w-full border-collapse text-left text-sm">
          <thead className="sticky top-0 bg-white">
            <tr className="border-b-2 border-ink">
              <th scope="col" className="py-2 pr-4">Time</th>
              <th scope="col" className="py-2 pr-4">Base wet-bulb</th>
              <th scope="col" className="py-2 pr-4">Summit wet-bulb</th>
              <th scope="col" className="py-2">Snowmaking</th>
            </tr>
          </thead>
          <tbody>
            {forecast.hours.map((h) => (
              <tr key={h.time} className="border-b border-base-lighter">
                <th scope="row" className="py-1.5 pr-4 font-normal">{dayHour(h.time, resort.timezone)}</th>
                <td className="py-1.5 pr-4">{degrees(h.baseWetBulbF)}</td>
                <td className="py-1.5 pr-4">{degrees(h.summitWetBulbF)}</td>
                <td className="py-1.5">{qualifies(h, resort.wetBulbThresholdF) ? "Yes" : "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function LoadError() {
  return (
    <Alert kind="error" heading="Forecast unavailable">
      The forecast couldn't be loaded. Try again in a few minutes.
    </Alert>
  );
}
