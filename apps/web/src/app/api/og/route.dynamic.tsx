import { bundledManifest, getLayer } from "@/lib/manifest";
import { ogCard } from "@/lib/og-card";
import { freetownPlaces, osmPlaces, unitIndex } from "@/lib/server-data";
import { fullName } from "@/lib/units";

/**
 * The unfurl card for any place, on request: /api/og?place=kroo-bay. A
 * reporter shares a link to the exact place they're writing about, and this
 * renders the preview that makes people click it.
 *
 * Named `route.dynamic.tsx` because it needs a server: the card depends on the
 * query string of each request. The static export for GitHub Pages leaves it
 * out — see next.config.mjs — so nothing on the site links to it. The cards
 * that the pages do link to are fixed, and are in /og.
 *
 * It runs on the Node runtime, which next/og supports. It used to declare
 * `runtime = "edge"`, and under the custom extension that fails `next build`
 * (Next 15 cannot find the edge route's client reference manifest). Keep
 * segment config out of this file unless a build proves it works.
 */
export async function GET(req: Request) {
  const sp = new URL(req.url).searchParams;
  const [placeId, layerId] = [sp.get("place"), sp.get("layer")];
  const place = placeId
    ? [...freetownPlaces(), ...osmPlaces()].find((p) => p.id === placeId)
    : undefined;
  const layer = layerId ? getLayer(bundledManifest, layerId) : undefined;
  const district = place && unitIndex().find((u) => u.pcode === place.district);

  return ogCard({
    heading: place?.name ?? "Sierra Leone",
    sub: district ? fullName(district) : "Open environmental evidence",
    caption: layer?.title.en ?? "A map of what satellites have seen",
    at: place && [place.lng, place.lat],
  });
}
