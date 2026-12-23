"use client";

/**
 * The card over the map: what is known about the area or the place the reader
 * chose. ROADMAP 2.4.
 *
 * For an area, today's honest answer is "nothing": all four layers are pending
 * and `manifest.stats.url` is null. That is worth showing rather than hiding.
 * A reader who taps a district and gets silence cannot tell whether the figure
 * is zero, missing, or still being built.
 *
 * The shape is already right for when ROADMAP 5.4 writes stats.json: a figure
 * keyed by p-code, with its range and its threshold beside it, in the same
 * visual unit — so the number cannot be screenshotted away from its caveats
 * (ROADMAP 5.5).
 */
import Link from "./Link";

import { levelBlocked } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { tr, type Lang } from "@/lib/i18n";
import type { Place } from "@/lib/places";
import type { Unit } from "@/lib/units";

function AboutUnit({ unit, lang, newTab }: { unit: Unit; lang: Lang; newTab?: "_blank" }) {
  const manifest = useManifest();
  const ready = manifest.layers.filter((l) => l.status === "ready");
  return (
    <>
      <h2>{unit.name}</h2>
      <p className="unit-level">
        {tr(unit.level, lang)}
        {/* The p-code is what a journalist needs in order to join this to an
            NDMA or Stats SL table. Show it where it can be copied. */}
        <code className="pcode">{unit.pcode}</code>
      </p>

      {levelBlocked(manifest, unit.level) && (
        <p className="unit-warning">{tr("boundaryWarning", lang)}</p>
      )}
      {!manifest.stats.url && <p className="unit-empty">{tr("noStats", lang)}</p>}

      {ready.length > 0 && (
        <ul className="unit-layers">
          {ready.map((l) => (
            <li key={l.id}>
              <span>{l.title[lang] ?? l.title.en}</span>
              <em>{l.unit}</em>
            </li>
          ))}
        </ul>
      )}

      {unit.level === "adm2" && (
        <Link href={`/districts/${unit.pcode}`} target={newTab}>
          {tr("aboutDistrict", lang)} →
        </Link>
      )}
    </>
  );
}

function AboutPlace({
  place,
  district,
  lang,
  onDistrict,
}: {
  place: Place;
  district: Unit | undefined;
  lang: Lang;
  onDistrict: (pcode: string) => void;
}) {
  return (
    <>
      <h2>{place.name}</h2>
      <p className="unit-level">
        {tr(place.kind, lang)}
        {/* Latitude first, the way every phone's map app reads it. */}
        <code className="pcode">
          {place.lat.toFixed(4)}, {place.lng.toFixed(4)}
        </code>
      </p>
      {place.approximate && <p className="unit-warning">{tr("approximate", lang)}</p>}
      {district && (
        <button type="button" className="link" onClick={() => onDistrict(district.pcode)}>
          {tr("inDistrict", lang, { name: district.name })} →
        </button>
      )}
    </>
  );
}

export default function Readout({
  unit,
  place,
  district,
  lang,
  newTab,
  onDistrict,
  onClose,
}: {
  unit: Unit | null;
  place: Place | null;
  /** The district `place` is in. */
  district: Unit | undefined;
  lang: Lang;
  /** Where links go, when not here. */
  newTab?: "_blank";
  onDistrict: (pcode: string) => void;
  onClose: () => void;
}) {
  return (
    // This element is always here, empty or not: a screen reader announces a
    // change inside a live region, not the arrival of one.
    <div className="readout-region" aria-live="polite">
      {(unit || place) && (
        <section className="unit-readout" aria-label={unit?.name ?? place?.name}>
          {/* The card and the part that scrolls are two elements on purpose:
              see .unit-body in globals.css. */}
          <div className="unit-body">
            <button
              type="button"
              className="unit-close"
              onClick={onClose}
              aria-label={tr("close", lang)}
            >
              ×
            </button>
            {unit ? (
              <AboutUnit unit={unit} lang={lang} newTab={newTab} />
            ) : (
              place && (
                <AboutPlace place={place} district={district} lang={lang} onDistrict={onDistrict} />
              )
            )}
          </div>
        </section>
      )}
    </div>
  );
}
