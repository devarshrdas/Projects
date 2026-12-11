import type { NextConfig } from "next";

const apiOrigin = (process.env.VELVET_API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/$/, "");

const config: NextConfig = {
  agentRules: false,
  experimental: { agentUpgrade: false },
  turbopack: { root: process.cwd() },
  outputFileTracingRoot: process.cwd(),
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
};

export default config;
