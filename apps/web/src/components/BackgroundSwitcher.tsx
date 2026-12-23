"use client";

/**
 * Map, satellite, or satellite with the names on it.
 *
 * Under the buttons, for as long as there are pictures on the map, it says
 * what they are. A cloudless mosaic looks like a photograph taken this morning.
 * The credit is here as well as on the map, where it folds away: whoever made
 * the pictures asks for it to be in sight.
 */
import { IMAGERY_CREDIT, IMAGERY_YEAR } from "@/lib/imagery";
import { tr, type Lang } from "@/lib/i18n";
import { BACKGROUNDS, type Background } from "@/lib/url-state";

const NAME = { map: "bgMap", satellite: "bgSatellite", hybrid: "bgHybrid" } as const;

export default function BackgroundSwitcher({
  lang,
  active,
  onSelect,
}: {
  lang: Lang;
  active: Background;
  onSelect: (background: Background) => void;
}) {
  return (
    <section className="panel" aria-label={tr("background", lang)}>
      <h2>{tr("background", lang)}</h2>
      {/* Toggles, for the reason given in AdminSwitcher. */}
      <div className="admin-switch three" role="group" aria-label={tr("background", lang)}>
        {BACKGROUNDS.map((id) => (
          <button
            key={id}
            type="button"
            aria-pressed={active === id}
            className={active === id ? "active" : ""}
            onClick={() => onSelect(id)}
          >
            {tr(NAME[id], lang)}
          </button>
        ))}
      </div>
      {active !== "map" && (
        <p className="imagery-note">
          {tr("imageryNote", lang, { year: IMAGERY_YEAR })}{" "}
          {/* Ours, word for word: a constant in lib/imagery.ts. */}
          <span dangerouslySetInnerHTML={{ __html: IMAGERY_CREDIT }} />
        </p>
      )}
    </section>
  );
}
