import { ImageResponse } from "next/og";
import { getPlace } from "@/lib/places";
import { bundledManifest, getLayer } from "@/lib/manifest";

/**
 * The unfurl card. This is the distribution mechanism: a reporter shares a link
 * to the exact place they're writing about, and this renders the preview that
 * makes people click it.
 *
 * Keep it self-contained — no external fetches, no remote fonts.
 *
 * Named `route.dynamic.tsx` because it needs a server: the card depends on the
 * query string of each request. The static export for GitHub Pages leaves it
 * out — see next.config.mjs. Nothing links to it yet (ROADMAP 7.2), so no
 * page is broken by its absence there.
 *
 * It runs on the Node runtime, which next/og supports. It used to declare
 * `runtime = "edge"`, and under the custom extension that fails `next build`
 * (Next 15 cannot find the edge route's client reference manifest). Keep
 * segment config out of this file unless a build proves it works.
 */
export async function GET(req: Request) {
  const sp = new URL(req.url).searchParams;
  const place = sp.get("place") ? getPlace(sp.get("place")!) : null;
  const layer = sp.get("layer") ? getLayer(bundledManifest, sp.get("layer")!) : null;

  const heading = place?.name ?? "Sierra Leone";
  const sub = place ? place.district : "Open environmental evidence";
  const caption = layer?.title.en ?? "Flooding, vegetation and land change";

  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          background: "#0d1117",
          color: "#e6edf3",
          padding: 64,
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ width: 10, height: 10, borderRadius: 999, background: "#38bdf8" }} />
          <div style={{ fontSize: 22, letterSpacing: 1.5, textTransform: "uppercase", color: "#8b98a5" }}>
            Salone Watch
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ fontSize: 86, fontWeight: 700, letterSpacing: -2, lineHeight: 1 }}>
            {heading}
          </div>
          <div style={{ fontSize: 30, color: "#8b98a5" }}>{sub}</div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 27, color: "#38bdf8" }}>{caption}</div>
          <div style={{ fontSize: 19, color: "#5b6b7a" }}>
            Observed by satellite · not a forecast
          </div>
        </div>
      </div>
    ),
    { width: 1200, height: 630 },
  );
}
