import { useEffect } from "react";

const features = [
  {
    title: "Hyperlocal forecasts",
    body: "Hourly forecasts for the base and the summit of each ski area, not a town 20 miles away.",
    tag: "Free",
  },
  {
    title: "Conditions reports",
    body: "Current readings from on-mountain stations, with the time of the last update.",
    tag: "Free",
  },
  {
    title: "Snowmaking windows",
    body: "Can they make snow tonight, and for how many hours? Answered up front for every area.",
    tag: "Free",
  },
  {
    title: "Base vs summit",
    body: "See temperature inversions and the difference between the lifts and the lodge.",
    tag: "Free",
  },
  {
    title: "Forecast accuracy",
    body: "Published scores against standard model forecasts, so you can judge us.",
    tag: "Free",
  },
  {
    title: "Open API",
    body: "The same forecasts as JSON for your own apps, dashboards and alerts.",
    tag: "Paid",
  },
];

const compareRows: [string, boolean, boolean][] = [
  ["Forecast for the base and the summit separately", true, false],
  ["Snowmaking windows", true, false],
  ["On-mountain station readings", true, false],
  ["Published accuracy scores", true, false],
  ["Open API", true, false],
  ["Forecasts for any location on Earth", false, true],
];

const faqs: [string, string][] = [
  ["Is ClosedSnow free?", "Forecasts and conditions reports for the ski areas we cover are free. The API is paid; pricing is not final."],
  ["Which ski areas do you cover?", "We start with Massanutten Resort in Virginia and add areas as each one gets its own model."],
  ["How are the forecasts made?", "We train a model on past weather data and on-mountain station readings for each ski area, then run it on the latest weather model output."],
  ["How accurate are they?", "We publish scores against standard model forecasts on the accuracy page once the forward test has run."],
  ["How do I use the API?", "Create a free account to get a key. Details and pricing will be on the API page."],
];

const footer: [string, string[]][] = [
  ["Product", ["Forecasts", "Accuracy", "API"]],
  ["Company", ["About", "Contact", "What's new"]],
  ["Legal", ["Terms of use", "Privacy policy"]],
];

const Check = ({ on }: { on: boolean }) => (
  <span
    role="img"
    aria-label={on ? "Yes" : "No"}
    className={on ? "font-bold text-storm-primary" : "text-storm-text-secondary"}
  >
    {on ? "✓" : "—"}
  </span>
);

export default function Home() {
  useEffect(() => { document.title = "ClosedSnow: Hyperlocal Ski Area Forecasts & Conditions Reports"; }, []);
  return (
    <>
      <header className="sticky top-0 z-10 border-b border-storm-border bg-storm-scrim backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
          <a href="/about" className="text-xl font-bold tracking-tight">
            ClosedSnow
          </a>
          <nav aria-label="Main" className="flex items-center gap-5 text-sm font-medium">
            <a href="/" className="hover:text-storm-primary">Dashboard</a>
            <a href="#features" className="hidden hover:text-storm-primary sm:inline">Features</a>
            <a href="#faq" className="hidden hover:text-storm-primary sm:inline">FAQ</a>
            <a href="/login" className="hover:text-storm-primary">Log in</a>
            <a href="/login?signup" className="rounded-sm bg-storm-primary-fill px-3 py-2 font-semibold text-white hover:bg-storm-primary-fill-hover">
              Create free account
            </a>
          </nav>
        </div>
      </header>

      <main>
        <section className="border-b border-storm-border-subtle bg-storm-panel">
          <div className="mx-auto max-w-4xl px-4 py-20 text-center sm:py-28">
            <h1 className="text-4xl font-bold tracking-tight sm:text-6xl">
              Hyperlocal Ski Area Forecasts &amp; Conditions Reports
            </h1>
            <p className="mx-auto mt-6 max-w-2xl text-lg text-storm-text-secondary">
              ClosedSnow provides free forecasts and conditions reports for select ski areas and an
              open paid API.
            </p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <a href="/" className="rounded-sm bg-storm-primary-fill px-5 py-3 font-semibold text-white hover:bg-storm-primary-fill-hover">
                Ask the guide
              </a>
              <a href="#" className="rounded-sm px-5 py-3 font-semibold text-storm-text shadow-[inset_0_0_0_1px_var(--color-storm-border-control)] hover:bg-storm-raised hover:shadow-[inset_0_0_0_1px_var(--color-storm-border-strong)]">
                Get an API key
              </a>
            </div>
          </div>
        </section>

        <section id="features" className="mx-auto max-w-6xl px-4 py-20">
          <h2 className="text-center text-3xl font-bold">Key features</h2>
          <ul className="mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {features.map((f) => (
              <li key={f.title} className="rounded-sm border border-storm-border bg-storm-panel p-6">
                <span
                  className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                    f.tag === "Free" ? "bg-storm-primary/15 text-storm-primary" : "bg-storm-raised text-storm-text"
                  }`}
                >
                  {f.tag}
                </span>
                <h3 className="mt-3 text-lg font-semibold">{f.title}</h3>
                <p className="mt-2 text-storm-text-secondary">{f.body}</p>
              </li>
            ))}
          </ul>
        </section>

        <section className="border-y border-storm-border-subtle bg-storm-panel">
          <div className="mx-auto max-w-4xl px-4 py-16 text-center">
            <h2 className="text-2xl font-bold sm:text-3xl">Built for the people who run and ride the mountain</h2>
            <p className="mt-4 text-storm-text-secondary">
              Skiers planning a night session, snowmakers watching the temperature, and developers
              who want the data. User reviews will go here once we have real ones.
            </p>
          </div>
        </section>

        <section className="mx-auto max-w-4xl px-4 py-20">
          <h2 className="text-center text-3xl font-bold">How we stack up</h2>
          <p className="mt-3 text-center text-storm-text-secondary">ClosedSnow compared with general weather apps.</p>
          <div className="mt-10 overflow-x-auto">
            <table className="w-full text-left">
              <thead>
                <tr className="border-b-2 border-storm-border text-sm">
                  <th scope="col" className="py-3 pr-4 font-semibold">Feature</th>
                  <th scope="col" className="px-4 py-3 text-center font-semibold text-storm-primary">ClosedSnow</th>
                  <th scope="col" className="px-4 py-3 text-center font-semibold">General weather apps</th>
                </tr>
              </thead>
              <tbody>
                {compareRows.map(([label, us, them]) => (
                  <tr key={label} className="border-b border-storm-border-subtle">
                    <th scope="row" className="py-3 pr-4 font-normal">{label}</th>
                    <td className="px-4 py-3 text-center"><Check on={us} /></td>
                    <td className="px-4 py-3 text-center"><Check on={them} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section id="faq" className="border-t border-storm-border-subtle bg-storm-panel">
          <div className="mx-auto max-w-3xl px-4 py-20">
            <h2 className="text-center text-3xl font-bold">Frequently asked questions</h2>
            <div className="mt-10 space-y-3">
              {faqs.map(([q, a]) => (
                <details key={q} className="rounded-sm border border-storm-border-subtle bg-storm-canvas p-5">
                  <summary className="cursor-pointer font-semibold">{q}</summary>
                  <p className="mt-3 text-storm-text-secondary">{a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-storm-border bg-storm-canvas text-storm-text-secondary">
        <div className="mx-auto grid max-w-6xl gap-8 px-4 py-12 sm:grid-cols-4">
          <div>
            <p className="text-lg font-bold text-storm-text">ClosedSnow</p>
            <p className="mt-2 text-sm">Hyperlocal ski area forecasts and conditions reports.</p>
          </div>
          {footer.map(([heading, links]) => (
            <nav key={heading} aria-label={heading}>
              <p className="font-semibold text-storm-text">{heading}</p>
              <ul className="mt-3 space-y-2 text-sm">
                {links.map((l) => (
                  <li key={l}><a href="#" className="hover:text-storm-text">{l}</a></li>
                ))}
              </ul>
            </nav>
          ))}
        </div>
        <p className="border-t border-storm-border-subtle px-4 py-4 text-center text-xs">
          © 2026 ClosedSnow. Not affiliated with the National Weather Service or Massanutten Resort.
        </p>
      </footer>
    </>
  );
}
