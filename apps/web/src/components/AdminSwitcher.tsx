"use client";

/**
 * Province / District / Chiefdom, or none. ROADMAP 2.4.
 *
 * Weight is shown next to each level on purpose. The reader this is built for
 * has a phone and patchy 3G, and chiefdom boundaries are roughly three times
 * the bytes of district ones. Making the cost visible is the difference
 * between a considered choice and an ambush.
 */
import Link from "next/link";

import { levelBlocked } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { tr, type Lang } from "@/lib/i18n";
import { ADMIN_LEVELS, type AdminLevelId } from "@/lib/url-state";

export default function AdminSwitcher({
  lang,
  level,
  onChange,
}: {
  lang: Lang;
  level: AdminLevelId | null;
  onChange: (level: AdminLevelId | null) => void;
}) {
  const manifest = useManifest();
  // Per level: districts are the 2017 structure, chiefdoms are not. The
  // warning belongs to the level on screen, not to the whole map.
  const blocked = level !== null && levelBlocked(manifest, level);
  const byId = new Map(manifest.admin.levels.map((l) => [l.id, l]));

  return (
    <section className="panel admin-panel" aria-label={tr("boundaries", lang)}>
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
          onClick={() => onChange(null)}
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
              onClick={() => onChange(id)}
            >
              {tr(id, lang)}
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
    </section>
  );
}
