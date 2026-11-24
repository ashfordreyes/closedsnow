import { useState, type FormEvent } from "react";
import { API_BASE, postJson } from "../data/api";
import { Alert } from "../components/Alert";
import { Button } from "../components/Button";
import { Code } from "../components/Code";

const SECTIONS = [
  { id: "overview", label: "Overview" },
  { id: "get-a-key", label: "Get a key" },
  { id: "authentication", label: "Authentication" },
  { id: "rate-limits", label: "Rate limits" },
  { id: "endpoints", label: "Endpoints" },
  { id: "examples", label: "Examples" },
  { id: "errors", label: "Errors" },
];

const ORIGIN = "https://closedsnow.example";

export function ApiDocsPage() {
  return (
    <div className="grid gap-10 lg:grid-cols-[14rem_1fr]">
      <nav aria-label="API documentation" className="lg:sticky lg:top-6 lg:self-start">
        <ul className="border-y border-base-lighter">
          {SECTIONS.map((s) => (
            <li key={s.id} className="border-b border-base-lighter last:border-b-0">
              <a href={`#${s.id}`} className="block px-4 py-2 text-base-darker no-underline hover:bg-base-lightest hover:text-primary">
                {s.label}
              </a>
            </li>
          ))}
        </ul>
      </nav>

      <div className="max-w-3xl space-y-10">
        <section id="overview" className="space-y-4">
          <h1 className="text-4xl">closedsnow API</h1>
          <Alert kind="info" heading="Coming soon">
            The API isn't live yet. This page describes the planned first version, and details may change before launch.
          </Alert>
          <p className="text-lg">
            The same snowmaking forecasts as the website, as JSON. Free for everyone. All you need is a key.
          </p>
        </section>

        <section id="get-a-key" className="space-y-4">
          <h2 className="text-2xl">Get a key</h2>
          <p>Enter your email and we'll send you a key. We only use your email for this key and for notices about breaking API changes.</p>
          <KeyForm />
        </section>

        <section id="authentication" className="space-y-4">
          <h2 className="text-2xl">Authentication</h2>
          <p>Send your key in the <code className="font-mono">Authorization</code> header of every request:</p>
          <Code label="Authorization header">{"Authorization: Bearer YOUR_API_KEY"}</Code>
          <p>Keep your key out of public code. If it leaks, request a new one with the same email.</p>
        </section>

        <section id="rate-limits" className="space-y-4">
          <h2 className="text-2xl">Rate limits</h2>
          <p>
            Each key can make <strong>10 requests per day</strong> for now. Forecasts update about once an hour, so polling more
            often won't get you newer data. When you go over the limit you get a <code className="font-mono">429</code> response.
          </p>
        </section>

        <section id="endpoints" className="space-y-6">
          <h2 className="text-2xl">Endpoints</h2>
          <Endpoint path="/v1/resorts" summary="List the resorts closedsnow forecasts." />
          <Code label="Example response">{`[
  {
    "slug": "massanutten",
    "name": "Massanutten Resort",
    "region": "Shenandoah Valley, Virginia",
    "timezone": "America/New_York",
    "wetBulbThresholdF": 28
  }
]`}</Code>
          <Endpoint path="/v1/resorts/{slug}/forecast" summary="The latest hourly snowmaking forecast for one resort." />
          <Code label="Example response">{`{
  "resort": "massanutten",
  "issuedAt": "2026-11-24T15:00:00Z",
  "current": {
    "observedAt": "2026-11-24T14:55:00Z",
    "base":   { "tempF": 36.4, "wetBulbF": 32.9, "humidityPct": 68 },
    "summit": { "tempF": 33.1, "wetBulbF": 30.2, "humidityPct": 72 },
    "windMph": 7
  },
  "hours": [
    { "time": "2026-11-24T15:00:00Z", "baseWetBulbF": 36.4, "summitWetBulbF": 34.2 }
  ]
}`}</Code>
          <p>Times are ISO 8601 in UTC. Temperatures are in °F.</p>
        </section>

        <section id="examples" className="space-y-4">
          <h2 className="text-2xl">Examples</h2>
          <h3 className="text-lg">curl</h3>
          <Code label="curl example">{`curl -H "Authorization: Bearer YOUR_API_KEY" \\
  ${ORIGIN}/v1/resorts/massanutten/forecast`}</Code>
          <h3 className="text-lg">Python</h3>
          <Code label="Python example">{`import requests

resp = requests.get(
    "${ORIGIN}/v1/resorts/massanutten/forecast",
    headers={"Authorization": "Bearer YOUR_API_KEY"},
    timeout=10,
)
resp.raise_for_status()
for hour in resp.json()["hours"]:
    print(hour["time"], hour["baseWetBulbF"], hour["summitWetBulbF"])`}</Code>
        </section>

        <section id="errors" className="space-y-4">
          <h2 className="text-2xl">Errors</h2>
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b-2 border-ink">
                <th scope="col" className="py-2 pr-4">Status</th>
                <th scope="col" className="py-2">Meaning</th>
              </tr>
            </thead>
            <tbody>
              {[
                ["401", "Missing or unknown API key."],
                ["404", "No resort with that slug."],
                ["429", "Daily request limit reached. Try again tomorrow (UTC)."],
                ["503", "No current forecast, for example during an upstream data outage."],
              ].map(([code, meaning]) => (
                <tr key={code} className="border-b border-base-lighter">
                  <th scope="row" className="py-2 pr-4 font-mono font-normal">{code}</th>
                  <td className="py-2">{meaning}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}

function Endpoint({ path, summary }: { path: string; summary: string }) {
  return (
    <div>
      <h3 className="font-mono text-lg">
        <span className="mr-2 rounded bg-primary-darker px-2 py-0.5 text-sm text-white">GET</span>
        {path}
      </h3>
      <p className="mt-1">{summary}</p>
    </div>
  );
}

function KeyForm() {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState<"idle" | "busy" | "sent" | "error">("idle");

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setStatus("busy");
    try {
      await postJson(`${API_BASE}/keys`, { email });
      setStatus("sent");
    } catch {
      setStatus("error");
    }
  }

  return (
    <div className="space-y-4">
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col">
          <label htmlFor="key-email" className="mb-1 font-bold">
            Email address
          </label>
          <input
            id="key-email"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="w-72 max-w-full border-2 border-base-dark px-3 py-2"
          />
        </div>
        <Button type="submit" disabled={status === "busy"}>
          {status === "busy" ? "Sending…" : "Email me a key"}
        </Button>
      </form>
      {status === "sent" && (
        <Alert kind="success" heading="Check your email">
          We sent your key to {email}.
        </Alert>
      )}
      {status === "error" && (
        <Alert kind="error" heading="Key signup isn't open yet">
          The API hasn't launched. Please check back soon.
        </Alert>
      )}
    </div>
  );
}
