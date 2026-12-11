import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  async rewrites() {
    if (process.env.STELLAWIKI_PORTAL_DEMO === "1") {
      return [{source: "/backend/:path*", destination: "/api/mock/:path*"}];
    }
    const api = process.env.STELLAWIKI_API_INTERNAL_URL || "http://stellawiki-api:8000";
    return [{source: "/backend/:path*", destination: `${api}/api/:path*`}];
  },
};

export default nextConfig;
