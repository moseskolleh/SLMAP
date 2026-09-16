"use client";

import Link from "next/link";
import { useManifest } from "@/lib/manifest-context";
import { tr, type Lang } from "@/lib/i18n";

export default function LayerPanel({
  lang,
  active,
  onSelect,
}: {
  lang: Lang;
  active: string | null;
  onSelect: (id: string | null) => void;
}) {
  const manifest = useManifest();
  return (
    <section className="panel" aria-label={tr("layers", lang)}>
      <h2>{tr("layers", lang)}</h2>
      <ul className="layer-list">
        {manifest.layers.map((l) => {
          const pending = l.status !== "ready";
          const isActive = active === l.id;
          return (
            <li key={l.id} className={pending ? "pending" : ""}>
              <button
                type="button"
                className={isActive ? "layer active" : "layer"}
                aria-pressed={isActive}
                disabled={pending}
                onClick={() => onSelect(isActive ? null : l.id)}
              >
                <span className="layer-title">
                  {l.title[lang] ?? l.title.en}
                  {pending && <em className="badge">{tr("comingSoon", lang)}</em>}
                </span>
                <span className="layer-blurb">{l.blurb[lang] ?? l.blurb.en}</span>
              </button>
              {/* The methods link stays live even for pending layers. Being
                  honest about what isn't built beats hiding it. */}
              <Link className="methods-link" href={`/methods/${l.methods}`}>
                {tr("methods", lang)} →
              </Link>
            </li>
          );
        })}
      </ul>

      <p className="disclaimer">{tr("notAForecast", lang)}</p>
    </section>
  );
}
