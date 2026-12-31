"use client";

import { useEffect, useRef } from "react";

import Link from "./Link";
import { years, type FloodPlace } from "@/lib/floods";
import { getLayer, type Layer } from "@/lib/manifest";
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

/** One of the marks as the map has it: see DIAMOND in lib/basemap.ts. */
function Mark({ near = false }: { near?: boolean }) {
  return (
    <svg className="mark" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
      <path className="edge" d="M10 .5 19.5 10 10 19.5 .5 10z" />
      <path d="M10 3.2 16.8 10 10 16.8 3.2 10z" />
      {near && <path className="edge" d="M10 6.8 13.2 10 10 13.2 6.8 10z" />}
    </svg>
  );
}

/** What the marks of the reported floods are. It is first and is never folded
 *  away: whoever sees the marks has to see that they are not all there is. */
function FloodMarks({
  floods,
  lang,
  onPictures,
  framed,
}: {
  floods: FloodPlace[];
  lang: Lang;
  onPictures: boolean;
  framed: boolean;
}) {
  return (
    <div className={onPictures ? "legend-floods on-pictures" : "legend-floods"}>
      <p className="legend-marks">
        <span>
          <Mark />{" "}
          {tr("floodMark", lang, { years: years(floods.flatMap((p) => p.floods)) })}
        </span>{" "}
        <span>
          <Mark near /> {tr("floodNear", lang)}
        </span>
      </p>
      <p className="legend-note">{tr("floodsNote", lang)}</p>
      {/* On the site the panel has it. */}
      {framed && (
        <Link href="/floods" target="_blank">
          {tr("allFloods", lang)} →
        </Link>
      )}
    </div>
  );
}

export default function Legend({
  layerId,
  floods,
  lang,
  onPictures,
  framed,
  onShowFloods,
}: {
  layerId: string | null;
  /** The places with a mark, or null when the marks are not shown. */
  floods: FloodPlace[] | null;
  lang: Lang;
  /** Satellite pictures are under the layer, and in its gaps. */
  onPictures: boolean;
  /** On somebody else's page, which has chosen what to show. */
  framed: boolean;
  onShowFloods: () => void;
}) {
  const manifest = useManifest();
  const layer = layerId ? getLayer(manifest, layerId) : undefined;
  const ready = layer?.status === "ready" ? layer : undefined;
  // What the marks are is at the top, and the button for them at the end.
  const body = useRef<HTMLDivElement>(null);
  const marked = floods !== null;
  useEffect(() => {
    if (marked) body.current?.scrollTo(0, 0);
  }, [marked]);
  if (!ready && !floods) return null;
  return (
    <div className="legend">
      <div className="legend-body" ref={body}>
        {floods && (
          <FloodMarks floods={floods} lang={lang} onPictures={onPictures} framed={framed} />
        )}
        {ready && (
          <LayerKey
            layer={ready}
            lang={lang}
            onPictures={onPictures}
            onShowFloods={floods || framed ? undefined : onShowFloods}
          />
        )}
      </div>
    </div>
  );
}

/** The maps of water. They leave the towns blank, and the floods there are what
 *  the reports are for. */
const WITHOUT_TOWNS = ["water-seen", "water-in-rains"];

function LayerKey({
  layer,
  lang,
  onPictures,
  onShowFloods,
}: {
  layer: Layer;
  lang: Lang;
  onPictures: boolean;
  /** When the marks of the reported floods are not on the map. */
  onShowFloods?: () => void;
}) {
  const ramp = paletteFor(layer.palette);
  const [lo, hi] = layer.domain ?? [0, 1];
  const diverging = layer.palette === "diverging";
  const words = layer.legend;
  // The map has lines in the gaps: see lib/gaps.ts.
  const unknown = onPictures ? undefined : words?.unknown;

  return (
    <div className="legend-layer">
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
        {onShowFloods && WITHOUT_TOWNS.includes(layer.id) && (
          <button type="button" className="link" onClick={onShowFloods}>
            {tr("showFloods", lang)}
          </button>
        )}
      </details>
    </div>
  );
}
