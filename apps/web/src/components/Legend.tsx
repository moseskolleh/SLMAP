"use client";

import { getLayer } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { paletteFor } from "@/lib/palettes";
import { tr, type Lang } from "@/lib/i18n";

/**
 * A diverging ramp's two arms are both dark, so a greyscale screenshot — or a
 * reader with a red-green colour vision deficiency — cannot tell +2 from -2 by
 * colour. The sign therefore has to be in the text. See tests/palettes.test.ts.
 */
const signed = (n: number, diverging: boolean) =>
  diverging && n > 0 ? `+${n}` : String(n);

export default function Legend({ layerId, lang }: { layerId: string | null; lang: Lang }) {
  const manifest = useManifest();
  if (!layerId) return null;
  const layer = getLayer(manifest, layerId);
  if (!layer || layer.status !== "ready") return null;

  const ramp = paletteFor(layer.palette);
  const [lo, hi] = layer.domain ?? [0, 1];
  const diverging = layer.palette === "diverging";

  return (
    <div className="legend">
      <strong>{layer.title[lang] ?? layer.title.en}</strong>
      <div
        className="ramp"
        style={{ background: `linear-gradient(to right, ${ramp.join(",")})` }}
      />
      <div className="ramp-labels">
        <span>{signed(lo, diverging)}</span>
        <span className="unit">{layer.unit}</span>
        <span>{signed(hi, diverging)}</span>
      </div>
      {/* Absence of observation is not absence of flooding. Say so where a
          user can actually see it, not only in the methods doc. */}
      <details className="nodata">
        <summary>{tr("noDataTitle", lang)}</summary>
        <p>{tr("noDataBody", lang)}</p>
      </details>
    </div>
  );
}
