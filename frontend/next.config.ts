import type { NextConfig } from "next";

// The browser only talks to this Next.js server. API calls under /api/v1 are proxied to
// FastAPI, so session cookies are first-party and no cross-origin setup is needed.
const API_ORIGIN = process.env.APPLYP_API_ORIGIN ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  output: "standalone",
  // Reading a job's requirements or explaining a score calls an LLM, which can take a minute
  // when the provider is rate limiting. The default proxy timeout (30 s) would cut it off.
  experimental: { proxyTimeout: 120_000 },
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${API_ORIGIN}/api/v1/:path*` }];
  },
  async headers() {
    // These apply to the app's own pages. Responses proxied from the API keep the API's
    // headers: the live browser view (noVNC) sets SAMEORIGIN so the application page can frame it.
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
