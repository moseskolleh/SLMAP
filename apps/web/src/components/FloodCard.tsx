"use client";

/**
 * The card over the map with the reports of one place's floods. ROADMAP 3.7.
 *
 * It may be long, so its name and the way to close it stay while it scrolls, but
 * for a window so low that only they would be there. And a screen reader is told
 * that it is there, and not all that is in it. What the
 * mark does not show is said on it, because a screenshot of the card is the most
 * that many a reader will see of it.
 */
import { useId, type RefObject } from "react";

import Floods from "./Floods";
import Link from "./Link";
import { fullPlace, years, type FloodList, type FloodPlace } from "@/lib/floods";
import { tr, type Lang } from "@/lib/i18n";
import type { Unit } from "@/lib/units";

export default function FloodCard({
  place,
  sources,
  district,
  lang,
  newTab,
  heading,
  onDistrict,
  onClose,
}: {
  place: FloodPlace;
  sources: FloodList["sources"];
  /** The district it is in. */
  district: Unit | undefined;
  lang: Lang;
  /** Where links go, when not here. */
  newTab?: "_blank";
  heading: RefObject<HTMLHeadingElement | null>;
  onDistrict: (pcode: string) => void;
  onClose: () => void;
}) {
  const id = useId();
  const name = fullPlace(place);
  const known = place.position === "place";
  return (
    <div className="readout-region">
      <section className="unit-readout report" aria-labelledby={id}>
        <div className="report-all">
          <header className="report-head">
            <h2 id={id} ref={heading} tabIndex={-1}>
              {name}
            </h2>
            <p className="unit-level">
              {tr("reportedFloods", lang)}, {years(place.floods)}
            </p>
            <button
              type="button"
              className="unit-close"
              onClick={onClose}
              aria-label={tr("close", lang)}
            >
              ×
            </button>
          </header>
          <div className="unit-body">
            {/* Before the list, where the mark is not on the place itself. */}
            {!known && (
              <p className="mark-note">
                {tr(place.position === "road" ? "floodAlong" : "floodInTown", lang)}
              </p>
            )}
            <Floods floods={place.floods} sources={sources} lang={lang} newTab={newTab} />
            <p className="mark-note">
              {tr("otherFloods", lang)}
              {place.floods.length > 1 && ` ${tr("longerList", lang)}`}
              {known && ` ${tr("floodThere", lang)}`}
            </p>
            <Link href={`/floods#${place.id}`} target={newTab}>
              {tr("floodInList", lang, { name })} →
            </Link>
            {district && (
              <button type="button" className="link" onClick={() => onDistrict(district.pcode)}>
                {tr("inDistrict", lang, { name: district.name })} →
              </button>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
