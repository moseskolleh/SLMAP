"use client";

/**
 * Province / District / Chiefdom, or none, and a way to go straight to a
 * district. ROADMAP 2.4.
 *
 * The list of districts is not only a shortcut. Tapping the map was the one
 * way to select an area, and a map cannot be tapped from a keyboard, or by
 * someone who cannot see where Karene is. Everything a tap does, this does.
 */
import Link from "next/link";

import { levelBlocked } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { tr, type Lang } from "@/lib/i18n";
import { fullName, type Unit } from "@/lib/units";
import { ADMIN_LEVELS, type AdminLevelId } from "@/lib/url-state";

export default function AdminSwitcher({
  lang,
  level,
  units,
  selected,
  onLevel,
  onSelect,
}: {
  lang: Lang;
  level: AdminLevelId | null;
  units: Unit[];
  /** p-code of the selected unit, at whatever level. */
  selected: string | null;
  onLevel: (level: AdminLevelId | null) => void;
  onSelect: (pcode: string) => void;
}) {
  const manifest = useManifest();
  // Per level: districts are the 2017 structure, chiefdoms are not. The
  // warning belongs to the level on screen, not to the whole map.
  const blocked = level !== null && levelBlocked(manifest, level);
  const byId = new Map(manifest.admin.levels.map((l) => [l.id, l]));
  const provinces = units.filter((u) => u.level === "adm1");
  const districts = units.filter((u) => u.level === "adm2");

  return (
    <section className="panel" aria-label={tr("boundaries", lang)}>
      <h2>{tr("boundaries", lang)}</h2>

      {/* A group of toggles rather than role="radiogroup": a real radio group
          owes the reader arrow-key navigation and a single tab stop, and one
          that claims the role without implementing it is worse for a screen
          reader than plain buttons. Same pattern as the language switch. */}
      <div className="admin-switch" role="group" aria-label={tr("boundaries", lang)}>
        <button
          type="button"
          aria-pressed={level === null}
          className={level === null ? "active" : ""}
          onClick={() => onLevel(null)}
        >
          {tr("boundariesOff", lang)}
        </button>
        {ADMIN_LEVELS.map((id) => {
          const meta = byId.get(id);
          const stale = levelBlocked(manifest, id);
          return (
            <button
              key={id}
              type="button"
              aria-pressed={level === id}
              className={[level === id ? "active" : "", stale ? "stale" : ""].join(" ").trim()}
              onClick={() => onLevel(id)}
            >
              {tr(id, lang)}{" "}
              {/* The count the file actually contains, not the count Sierra
                  Leone has. Where they differ the reader needs to see it. */}
              {meta && <em className="count">{meta.count}</em>}
            </button>
          );
        })}
      </div>

      {blocked && (
        <p className="disclaimer" role="note">
          {tr("boundaryWarning", lang)}{" "}
          <Link href="/methods/admin-boundaries">{tr("methods", lang)} →</Link>
        </p>
      )}

      <label className="go-to">
        <span>{tr("goToDistrict", lang)}</span>
        <select
          value={districts.some((d) => d.pcode === selected) ? selected! : ""}
          onChange={(e) => e.target.value && onSelect(e.target.value)}
        >
          <option value="" disabled>
            {tr("chooseDistrict", lang)}
          </option>
          {provinces.map((p) => (
            <optgroup key={p.pcode} label={fullName(p)}>
              {districts
                .filter((d) => d.parent === p.pcode)
                .map((d) => (
                  <option key={d.pcode} value={d.pcode}>
                    {d.name}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
      </label>
    </section>
  );
}
