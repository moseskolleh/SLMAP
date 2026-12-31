"use client";

/**
 * The switch for the marks of the reported floods, which lie over any layer, and
 * a list of their places. ROADMAP 3.7.
 *
 * The list is no shortcut only: a mark on the map cannot be tapped from a
 * keyboard, or by someone who cannot see it. Everything a tap does, this does.
 */
import type { RefObject } from "react";

import Link from "./Link";
import { byArea, fullPlace, years, type FloodPlace } from "@/lib/floods";
import { tr, type Lang } from "@/lib/i18n";

export default function FloodPanel({
  lang,
  places,
  on,
  open,
  control,
  onSwitch,
  onChoose,
  onRead,
}: {
  lang: Lang;
  places: FloodPlace[];
  on: boolean;
  /** The one whose reports are on the card. */
  open: FloodPlace | null;
  control: RefObject<HTMLInputElement | null>;
  onSwitch: (on: boolean) => void;
  onChoose: (place: FloodPlace) => void;
  /** Go to the card. */
  onRead: () => void;
}) {
  return (
    <section className="panel reported" aria-label={tr("reportedFloods", lang)}>
      <h2>{tr("reportedFloods", lang)}</h2>
      <label className="check">
        <input
          ref={control}
          type="checkbox"
          checked={on}
          onChange={(e) => onSwitch(e.target.checked)}
        />
        <span>{tr("showFloods", lang)}</span>
      </label>
      <p className="panel-note">
        {tr("floodsBlurb", lang, { years: years(places.flatMap((p) => p.floods)) })}
      </p>
      {on && (
        <label className="go-to">
          <span>{tr("goToFlood", lang)}</span>
          <select
            value={open?.id ?? ""}
            onChange={(e) => {
              const place = places.find((p) => p.id === e.target.value);
              if (place) onChoose(place);
            }}
          >
            <option value="" disabled>
              {tr("chooseFlood", lang)}
            </option>
            {byArea(places).map(({ area, places: some }) => (
              <optgroup key={area} label={tr(area, lang)}>
                {some.map((p) => (
                  <option key={p.id} value={p.id}>
                    {fullPlace(p)}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
      )}
      {open && (
        <p className="read">
          <button type="button" className="link" onClick={onRead}>
            {tr("readFloods", lang, { name: fullPlace(open) })}
          </button>
        </p>
      )}
      <p className="read">
        <Link href="/floods">{tr("allFloods", lang)} →</Link>
      </p>
    </section>
  );
}
