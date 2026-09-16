"use client";

import { getLayer } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { tr, type Lang } from "@/lib/i18n";

const RAMPS: Record<string, string[]> = {
  water: ["#f0f9ff", "#bae6fd", "#7dd3fc", "#0ea5e9", "#0369a1"],
  terrain: ["#1a4d2e", "#4f772d", "#90a955", "#ecf39e", "#ffffff"],
  diverging: ["#8c510a", "#d8b365", "#f5f5f5", "#5ab4ac", "#01665e"],
};

export default function Legend({ layerId, lang }: { layerId: string | null; lang: Lang }) {
  const manifest = useManifest();
  if (!layerId) return null;
  const layer = getLayer(manifest, layerId);
  if (!layer || layer.status !== "ready") return null;

  const ramp = RAMPS[layer.palette ?? "water"] ?? RAMPS.water;
  const [lo, hi] = layer.domain ?? [0, 1];

  return (
    <div className="legend">
      <strong>{layer.title[lang] ?? layer.title.en}</strong>
      <div
        className="ramp"
        style={{ background: `linear-gradient(to right, ${ramp.join(",")})` }}
      />
      <div className="ramp-labels">
        <span>{lo}</span>
        <span className="unit">{layer.unit}</span>
        <span>{hi}</span>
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
