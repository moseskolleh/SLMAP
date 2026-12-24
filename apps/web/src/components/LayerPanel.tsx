"use client";

import Link from "./Link";
import { useManifest } from "@/lib/manifest-context";
import { periodName, tr, type Lang } from "@/lib/i18n";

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
  const nothingYet = manifest.layers.every((l) => l.status !== "ready");
  return (
    <section className="panel" aria-label={tr("layers", lang)}>
      <h2>{tr("layers", lang)}</h2>
      {nothingYet && <p className="panel-note">{tr("layersPending", lang)}</p>}
      <ul className="layer-list">
        {manifest.layers.map((l) => {
          const title = l.title[lang] ?? l.title.en;
          const blurb = l.blurb[lang] ?? l.blurb.en;
          // The methods link stays live even for a pending layer. Being honest
          // about what isn't built beats hiding it.
          const methods = (
            <Link className="methods-link" href={`/methods/${l.methods}`}>
              {tr(l.status === "ready" ? "methods" : "methodsPending", lang)}
              <span className="sr-only">: {title}</span> →
            </Link>
          );

          if (l.status !== "ready") {
            // Words, not a disabled button. A button nobody can press is
            // skipped by the keyboard, and with it what the layer will be.
            return (
              <li key={l.id} className="pending">
                <div className="layer">
                  <span className="layer-title">
                    {title} <em className="badge">{tr("comingSoon", lang)}</em>
                  </span>
                  <span className="layer-blurb">{blurb}</span>
                </div>
                {methods}
              </li>
            );
          }
          const isActive = active === l.id;
          return (
            <li key={l.id}>
              <button
                type="button"
                className={isActive ? "layer active" : "layer"}
                aria-pressed={isActive}
                onClick={() => onSelect(isActive ? null : l.id)}
              >
                <span className="layer-title">{title}</span>
                {l.period && <span className="layer-when">{periodName(l.period, lang)}</span>}
                <span className="layer-blurb">{blurb}</span>
              </button>
              {methods}
            </li>
          );
        })}
      </ul>

      <p className="disclaimer">{tr("notAForecast", lang)}</p>
    </section>
  );
}
