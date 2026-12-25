"use client";

import { getLayer } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { LAYER_OPACITY, paletteFor } from "@/lib/palettes";
import { periodName, tr, type Lang } from "@/lib/i18n";

/**
 * A diverging ramp's two arms are both dark, so a greyscale screenshot — or a
 * reader with a red-green colour vision deficiency — cannot tell +2 from -2 by
 * colour. The sign therefore has to be in the text. See tests/palettes.test.ts.
 */
const signed = (n: number, diverging: boolean) =>
  diverging && n > 0 ? `+${n}` : String(n).replace("-", "\u2212"); // a minus, and not a hyphen

/** LAYER_OPACITY as the last two digits of a colour. */
const VEIL = Math.round(LAYER_OPACITY * 255).toString(16);

export default function Legend({
  layerId,
  lang,
  onPictures,
}: {
  layerId: string | null;
  lang: Lang;
  /** Satellite pictures are under the layer, and in its gaps. */
  onPictures: boolean;
}) {
  const manifest = useManifest();
  if (!layerId) return null;
  const layer = getLayer(manifest, layerId);
  if (!layer || layer.status !== "ready") return null;

  const ramp = paletteFor(layer.palette);
  const [lo, hi] = layer.domain ?? [0, 1];
  const diverging = layer.palette === "diverging";
  const words = layer.legend;
  // The map has lines in the gaps: see lib/gaps.ts.
  const unknown = onPictures ? undefined : words?.unknown;

  return (
    <div className="legend">
      <div className="legend-body">
        <p className="legend-head">
          <strong>{layer.title[lang] ?? layer.title.en}</strong>
          {/* Which month this is. In the rains it is not the last one. */}
          {layer.period && <span>{periodName(layer.period, lang)}</span>}
        </p>
        {/* As the map paints it: what is under the layer comes through. */}
        <div
          className="ramp"
          style={{
            background: `linear-gradient(to right, ${ramp.map((stop) => stop + VEIL).join(",")}),
              var(${onPictures ? "--pictures" : "--land"})`,
          }}
        />
        <div className="ramp-labels">
          <span>{signed(lo, diverging)}</span>
          <span>{layer.unit}</span>
          <span>{signed(hi, diverging)}</span>
        </div>
        {words && (
          <div className="ramp-words">
            <span>{words.low[lang] ?? words.low.en}</span>
            {words.middle && (
              <span className="middle">{words.middle[lang] ?? words.middle.en}</span>
            )}
            <span>{words.high[lang] ?? words.high.en}</span>
          </div>
        )}
        {words?.note && <p className="legend-note">{words.note[lang] ?? words.note.en}</p>}
        {/* Absence of observation is not absence of flooding. Say so where a
            user can actually see it, not only in the methods doc. What a gap
            means is not the same for every layer, so a layer can say it itself.
            Where the map has lines in the gaps, they are shown here. */}
        <details className={unknown ? "nodata unknown" : "nodata"}>
          <summary>
            {unknown
              ? (unknown[lang] ?? unknown.en)
              : tr(words ? "blankTitle" : "noDataTitle", lang)}
          </summary>
          <p>{words ? (words.blank[lang] ?? words.blank.en) : tr("noDataBody", lang)}</p>
        </details>
      </div>
    </div>
  );
}
