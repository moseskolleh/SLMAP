/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // maplibre-gl ships its own worker; leave it alone.
  transpilePackages: ["maplibre-gl"],
  async headers() {
    return [
      {
        // The manifest is the contract. Cache it briefly, revalidate often.
        // This header was inert until ROADMAP 0.5: it named a route that did
        // not exist, while lib/manifest.ts imported the JSON statically, so
        // every pipeline run needed a redeploy to reach a reader. The route
        // exists now, and its own handler sets the same value for deployments
        // that do not go through Vercel's edge.
        source: "/api/manifest",
        headers: [
          { key: "Cache-Control", value: "public, s-maxage=3600, stale-while-revalidate=86400" },
        ],
      },
    ];
  },
};
export default nextConfig;
