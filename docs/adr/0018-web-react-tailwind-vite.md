# ADR-0018: web/ is React, TypeScript, Tailwind CSS and Vite; home page layout follows opensnow.com
- Date: 2026-12-01
- Status: superseded by ADR-0036
- Context: After ADR-0017 the user chose React and Tailwind CSS for the restarted site, and asked for opensnow.com's home page layout only. The user may rename the product later to avoid IP issues.
- Decision: `web/` is a Vite single-page app with React, TypeScript and Tailwind CSS v4 (Vite plugin, theme tokens in `src/index.css`). No router, no USWDS, no component library yet. The home page (`src/Home.tsx`) follows the opensnow section order (header, hero, key features, social proof, comparison table, FAQ, footer) with original copy, colors and name. The product name is written in `Home.tsx` only, so a rename is a text edit. Payments, API pricing and other pages are not decided and not built.
- Alternatives: Plain HTML/CSS (simpler, but the user wants React). Next.js (needs a server or a heavier export; not needed for one page).
- Consequences: Client-side rendering means little content for search engines until pre-rendering is added. Social proof is a placeholder, with no invented reviews. Comparison rows are draft claims to verify before launch.
