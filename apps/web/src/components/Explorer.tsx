"use client";

import { useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";

import LayerPanel from "./LayerPanel";
import SearchBox from "./SearchBox";
import Legend from "./Legend";
import { getPlace, type Place } from "@/lib/places";
import { parseView, serialiseView, DEFAULT_VIEW, type ViewState } from "@/lib/url-state";
import { tr, LANGS, type Lang } from "@/lib/i18n";

// MapLibre touches window on import — keep it off the server.
const MapView = dynamic(() => import("./MapView"), {
  ssr: false,
  loading: () => <div className="map map-loading" />,
});

export default function Explorer() {
  const router = useRouter();
  const sp = useSearchParams();
  const [view, setView] = useState<ViewState>(DEFAULT_VIEW);
  const [copied, setCopied] = useState(false);

  // Hydrate from the URL once, then treat local state as the source of truth.
  useEffect(() => {
    const v = parseView(new URLSearchParams(sp.toString()));
    const place = v.place ? getPlace(v.place) : null;
    setView(place ? { ...v, lng: place.lng, lat: place.lat, zoom: place.zoom } : v);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Mirror state back to the URL without adding history entries on every pan.
  const sync = useCallback(
    (next: ViewState) => {
      window.history.replaceState(null, "", `/?${serialiseView(next)}`);
    },
    [],
  );

  const update = useCallback(
    (patch: Partial<ViewState>) => {
      setView((prev) => {
        const next = { ...prev, ...patch };
        sync(next);
        return next;
      });
    },
    [sync],
  );

  const pickPlace = useCallback(
    (p: Place) => update({ lng: p.lng, lat: p.lat, zoom: p.zoom, place: p.id }),
    [update],
  );

  async function copyLink() {
    await navigator.clipboard.writeText(window.location.href);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  const lang: Lang = view.lang;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="wordmark">{tr("wordmark", lang)}</span>
          <span className="tagline">{tr("tagline", lang)}</span>
        </div>

        <SearchBox lang={lang} onPick={pickPlace} />

        <div className="topbar-actions">
          <div className="lang-switch" role="group" aria-label="Language">
            {LANGS.map((l) => (
              <button
                key={l.id}
                type="button"
                aria-pressed={lang === l.id}
                className={lang === l.id ? "active" : ""}
                onClick={() => update({ lang: l.id })}
              >
                {l.native}
              </button>
            ))}
          </div>
          <button type="button" className="share" onClick={copyLink}>
            {copied ? tr("copied", lang) : tr("share", lang)}
          </button>
        </div>
      </header>

      <main className="body">
        <aside className="sidebar">
          <LayerPanel
            lang={lang}
            active={view.layer}
            onSelect={(id) => update({ layer: id })}
          />
        </aside>

        <div className="map-wrap">
          <MapView view={view} onMove={(p) => update(p)} />
          <Legend layerId={view.layer} lang={lang} />
        </div>
      </main>
    </div>
  );
}
