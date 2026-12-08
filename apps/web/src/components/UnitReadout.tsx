"use client";

/**
 * What is published for the administrative unit the reader just tapped.
 * ROADMAP 2.4.
 *
 * Today the honest answer is "nothing": all four layers are pending and
 * `manifest.stats.url` is null. That answer is worth showing rather than
 * hiding, because a reader who taps a district and gets silence cannot tell
 * whether the figure is zero, missing, or still being built.
 *
 * The shape is already right for when ROADMAP 5.4 writes stats.json: a figure
 * keyed by p-code, with its range and its threshold beside it, in the same
 * visual unit — so the number cannot be screenshotted away from its caveats
 * (ROADMAP 5.5).
 */
import { levelBlocked } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { tr, type Lang } from "@/lib/i18n";
import type { AdminUnit } from "./MapView";

export default function UnitReadout({
  unit,
  lang,
  onClose,
}: {
  unit: AdminUnit | null;
  lang: Lang;
  onClose: () => void;
}) {
  const manifest = useManifest();
  if (!unit) return null;

  const levelLabel = tr(unit.level, lang);
  const statsPublished = Boolean(manifest.stats.url);

  return (
    <aside className="unit-readout" aria-live="polite">
      {/* The card and the part that scrolls are two elements on purpose: see
          .unit-body in globals.css. */}
      <div className="unit-body">
        <button type="button" className="unit-close" onClick={onClose} aria-label={tr("close", lang)}>
          ×
        </button>

        <h3>{unit.name}</h3>
        <p className="unit-level">
          {levelLabel}
          {/* The p-code is what a journalist needs in order to join this to an
              NDMA or Stats SL table. Show it where it can be copied. */}
          {unit.pcode && <code className="pcode">{unit.pcode}</code>}
        </p>

        {levelBlocked(manifest, unit.level) && (
          <p className="unit-warning">{tr("boundaryWarning", lang)}</p>
        )}

        {!statsPublished && <p className="unit-empty">{tr("noStats", lang)}</p>}

        <ul className="unit-layers">
          {manifest.layers.map((l) => (
            <li key={l.id}>
              <span>{l.title[lang] ?? l.title.en}</span>
              <em>{l.status === "ready" ? l.unit : tr("comingSoon", lang)}</em>
            </li>
          ))}
        </ul>
      </div>
    </aside>
  );
}
