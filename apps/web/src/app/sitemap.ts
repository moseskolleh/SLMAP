import type { MetadataRoute } from "next";

import { districts } from "@/lib/districts";
import { methodsPages } from "@/lib/methods";
import { pageUrl } from "@/lib/site";

export const dynamic = "force-static";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    "/",
    "/districts",
    ...districts().map((d) => `/districts/${d.unit.pcode}`),
    "/floods",
    "/data",
    "/methods",
    ...methodsPages().map((m) => `/methods/${m.slug}`),
    "/about",
  ].map((path) => ({ url: pageUrl(path) }));
}
