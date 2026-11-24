import type { ReactNode } from "react";

// USWDS summary box: the key takeaway of a page.
export function SummaryBox({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <section aria-label={heading} className="rounded border border-info-light bg-info-lighter p-6">
      <h2 className="mb-2 text-base font-bold uppercase tracking-wide text-base-darker">{heading}</h2>
      {children}
    </section>
  );
}
