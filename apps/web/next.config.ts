import type { NextConfig } from "next";

const API = process.env.MUTINY_API_URL || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // Docker copies .next/standalone; Netlify's Next.js runtime needs the default output.
  output: process.env.NETLIFY ? undefined : "standalone",
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
