import type { NextConfig } from "next";

// The desktop shell serves this app as static files from inside the installer, so there is
// no Next.js server: no route handlers, no middleware, no custom headers. The Content
// Security Policy therefore lives in src-tauri/tauri.conf.json, not here.
const nextConfig: NextConfig = {
  output: "export",
  // `/3d/index.html` rather than `/3d.html`, which the app protocol resolves without guesswork.
  trailingSlash: true,
  // The dev-only route badge sits in the bottom-left corner, on top of the basemap picker
  // (DESIGN.md §4 rule 4).
  devIndicators: false,
  experimental: { useTypeScriptCli: false },
  turbopack: { root: __dirname },
  // USWDS packages import each other by bare name (`uswds-core`), so Sass needs their
  // parent directory on its load path.
  sassOptions: { loadPaths: ["node_modules/@uswds/uswds/packages"] },
};

export default nextConfig;
