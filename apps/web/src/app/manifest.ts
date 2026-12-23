import type { MetadataRoute } from "next";

import { withBase } from "@/lib/base-path";

export const dynamic = "force-static";

/** What a phone needs to put the site on its home screen, where it opens
 *  without a browser around it and, after one visit, without a connection. */
export default function manifest(): MetadataRoute.Manifest {
  const png = (file: string, size: number) => ({
    src: withBase(`/icons/${file}`),
    type: "image/png",
    sizes: `${size}x${size}`,
  });
  return {
    id: withBase("/"),
    name: "Salone Watch",
    short_name: "Salone Watch",
    description: "Open environmental evidence for Sierra Leone",
    start_url: withBase("/"),
    scope: withBase("/"),
    display: "standalone",
    background_color: "#0369a1",
    theme_color: "#0369a1",
    icons: [
      png("icon-192.png", 192),
      png("icon-512.png", 512),
      { ...png("maskable-512.png", 512), purpose: "maskable" },
    ],
  };
}
