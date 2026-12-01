"use client";

import { useEffect } from "react";

export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  return (
    <main className="notice-page">
      <section className="notice-card" role="alert">
        <p className="panel-kicker">Render error</p>
        <h1>View failed to render.</h1>
        
        <button type="button" className="usa-button" onClick={reset}>Retry</button>
      </section>
    </main>
  );
}
