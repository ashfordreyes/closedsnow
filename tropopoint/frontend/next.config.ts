import type { NextConfig } from "next";

// React's development build uses eval() for debugging features such as reconstructing
// server-side stacks in the browser; the production build never does.
const isDev = process.env.NODE_ENV === "development";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // The dev-only route badge sits in the bottom-left corner, on top of the basemap picker
  // (DESIGN.md §4 rule 4).
  devIndicators: false,
  experimental: { useTypeScriptCli: false },
  turbopack: { root: __dirname },
  // USWDS packages import each other by bare name (`uswds-core`), so Sass needs their
  // parent directory on its load path.
  sassOptions: { loadPaths: ["node_modules/@uswds/uswds/packages"] },
  async headers() {
    return [{
      source: "/(.*)",
      headers: [
        { key: "Content-Security-Policy", value: `default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; img-src 'self' data: blob: https:; connect-src 'self' https:; script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:` },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    }];
  },
};

export default nextConfig;
