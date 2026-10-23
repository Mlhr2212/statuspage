/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  reactStrictMode: true,
  async rewrites() {
    // The browser only ever talks to this origin; the Next server proxies
    // API calls to the FastAPI service. This keeps the session cookie
    // SameSite=Lax with no cross-site exposure.
    const api = process.env.API_INTERNAL_URL || "http://localhost:8000";
    return [{ source: "/backend/:path*", destination: `${api}/:path*` }];
  },
};

module.exports = nextConfig;
