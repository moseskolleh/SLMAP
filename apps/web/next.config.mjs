/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // maplibre-gl ships its own worker; leave it alone.
  transpilePackages: ["maplibre-gl"],
  async headers() {
    return [
      {
        // The manifest is the contract. Cache it briefly, revalidate often.
        source: "/api/manifest",
        headers: [
          { key: "Cache-Control", value: "public, s-maxage=3600, stale-while-revalidate=86400" },
        ],
      },
    ];
  },
};
export default nextConfig;
