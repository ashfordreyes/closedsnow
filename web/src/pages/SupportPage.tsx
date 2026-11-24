import { useState, type FormEvent } from "react";
import { API_BASE, postJson } from "../data/api";
import { Alert } from "../components/Alert";
import { Button } from "../components/Button";
import { amountAt, FREQUENCIES, LAST_POSITION, positionOf, type Frequency } from "../lib/support";

type Result = { kind: "thanks" } | { kind: "error" } | null;

export function SupportPage() {
  const [position, setPosition] = useState(positionOf(5));
  const [frequency, setFrequency] = useState<Frequency>("one_time");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result>(null);

  const amount = amountAt(position);
  const suffix = amount === 0 ? "" : FREQUENCIES.find((f) => f.value === frequency)!.suffix;
  const label = `$${amount}${suffix}`;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setResult(null);
    if (amount === 0) {
      setResult({ kind: "thanks" });
      return;
    }
    setBusy(true);
    try {
      // api/ creates a Stripe Checkout Session for this amount and returns its hosted URL.
      const { url } = await postJson<{ url: string }>(`${API_BASE}/support/checkout`, { amountUsd: amount, frequency });
      window.location.assign(url);
    } catch {
      setResult({ kind: "error" });
      setBusy(false);
    }
  }

  return (
    <div className="max-w-2xl space-y-6">
      <h1 className="text-4xl">Support closedsnow</h1>
      <p className="text-lg">
        closedsnow is free, and it stays free. Pay what it's worth to you, including nothing. Paying doesn't unlock anything;
        it covers servers and data so the forecasts and the API can stay open.
      </p>

      <form onSubmit={onSubmit} className="space-y-6 rounded border border-base-lighter p-6">
        <fieldset>
          <legend className="mb-2 font-bold">How often?</legend>
          <div className="flex flex-wrap gap-3">
            {FREQUENCIES.map((f) => (
              <label
                key={f.value}
                className="flex cursor-pointer items-center gap-2 rounded border-2 border-base-lighter px-4 py-2 has-checked:border-primary has-checked:bg-primary-lighter has-focus-visible:outline-4 has-focus-visible:outline-focus"
              >
                <input
                  type="radio"
                  name="frequency"
                  value={f.value}
                  checked={frequency === f.value}
                  onChange={() => setFrequency(f.value)}
                  className="size-5 accent-primary focus-visible:outline-none"
                />
                {f.label}
              </label>
            ))}
          </div>
        </fieldset>

        <div>
          <label htmlFor="amount" className="font-bold">
            How much?
          </label>
          <p className="my-3 text-5xl font-bold" aria-hidden="true">
            {label}
          </p>
          <input
            id="amount"
            type="range"
            min={0}
            max={LAST_POSITION}
            step={1}
            value={position}
            onChange={(e) => setPosition(Number(e.target.value))}
            aria-valuetext={amount === 0 ? "$0, free" : label}
            className="w-full accent-primary"
          />
          <div className="mt-1 flex justify-between text-sm text-base-dark" aria-hidden="true">
            <span>$0</span>
            <span>$20</span>
          </div>
          <p className="mt-3 text-sm text-base-dark">
            {amount === 0
              ? "$0 is fine. No card or account needed."
              : "You'll pay securely on Stripe. We never see your card details."}
            {amount > 0 && frequency !== "one_time" && " Cancel any time."}
          </p>
        </div>

        <Button type="submit" disabled={busy}>
          {amount === 0 ? "Continue for free" : busy ? "Opening checkout…" : `Continue to payment (${label})`}
        </Button>
      </form>

      {result?.kind === "thanks" && (
        <Alert kind="success" heading="Thank you!">
          You're all set. Everything on closedsnow stays free for you.
        </Alert>
      )}
      {result?.kind === "error" && (
        <Alert kind="error" heading="Checkout isn't available yet">
          Payments aren't switched on yet. Thanks for wanting to help. Please check back soon.
        </Alert>
      )}

      <section className="space-y-2 text-base-darker">
        <h2 className="text-xl text-ink">Good to know</h2>
        <ul className="list-disc space-y-1 pl-6">
          <li>Payments are handled by Stripe. closedsnow never stores card details.</li>
          <li>closedsnow isn't a nonprofit, so payments aren't tax-deductible donations.</li>
          <li>Paying doesn't change your forecasts, your API limits or anything else.</li>
        </ul>
      </section>
    </div>
  );
}
