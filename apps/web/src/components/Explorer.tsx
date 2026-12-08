"use client";

import { useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";

import LayerPanel from "./LayerPanel";
import AdminSwitcher from "./AdminSwitcher";
import UnitReadout from "./UnitReadout";
import SearchBox from "./SearchBox";
import Legend from "./Legend";
import type { AdminUnit } from "./MapView";
import { getPlace, type Place } from "@/lib/places";
import { parseView, serialiseView, DEFAULT_VIEW, type ViewState } from "@/lib/url-state";
import { tr, LANGS, type Lang } from "@/lib/i18n";
import { BUNDLED, ManifestProvider } from "@/lib/manifest-context";
import { withBase } from "@/lib/base-path";
import type { ResolvedManifest } from "@/lib/manifest";

// MapLibre touches window on import — keep it off the server.
const MapView = dynamic(() => import("./MapView"), {
  ssr: false,
  loading: () => <div className="map map-loading" />,
});

export default function Explorer() {
  const [view, setView] = useState<ViewState>(DEFAULT_VIEW);
  const [copied, setCopied] = useState(false);
  // Start from the copy committed to the repo so the first paint is instant and
  // a fresh clone works offline, then swap in whatever the pipeline last
  // published. ROADMAP 0.5.
  const [resolved, setResolved] = useState<ResolvedManifest>(BUNDLED);
  // The unit the reader tapped. `view.unit` carries its p-code so the
  // selection survives a shared link; this carries the name and level so the
  // readout can render without waiting for a boundary lookup.
  const [unit, setUnit] = useState<AdminUnit | null>(null);

  // Hydrate from the URL once, then treat local state as the source of truth —
  // pans write back to the URL with replaceState, so re-reading it would fight
  // the map. Reading window.location here rather than useSearchParams is what
  // makes the empty dependency array honest: nothing reactive is read, so
  // there is nothing to suppress. This effect only ever runs in the browser.
  useEffect(() => {
    const v = parseView(new URLSearchParams(window.location.search));
    const place = v.place ? getPlace(v.place) : null;
    setView(place ? { ...v, lng: place.lng, lat: place.lat, zoom: place.zoom } : v);
  }, []);

  // The manifest is fetched, not bundled, so a pipeline run reaches readers
  // without a redeploy. If the fetch fails we keep the bundled copy — a stale
  // map beats a blank one — and the banner below says which one is on screen.
  useEffect(() => {
    let live = true;
    fetch(withBase("/api/manifest"))
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((m: ResolvedManifest) => {
        if (live) setResolved(m);
      })
      .catch((e: unknown) => {
        if (!live) return;
        setResolved({
          ...BUNDLED,
          problems: [
            ...BUNDLED.problems,
            `Could not load the live manifest (${e instanceof Error ? e.message : String(e)}). ` +
              `Showing the version built into this page.`,
          ],
        });
      });
    return () => {
      live = false;
    };
  }, []);

  // Mirror state back to the URL without adding history entries on every pan.
  const sync = useCallback(
    (next: ViewState) => {
      window.history.replaceState(null, "", `${withBase("/")}?${serialiseView(next)}`);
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

  const pickUnit = useCallback(
    (u: AdminUnit | null) => {
      setUnit(u);
      // Only a p-code can be put in a URL and mean the same thing tomorrow.
      // If a unit somehow has none, the selection stays local to this
      // session and the link does not pretend otherwise.
      update({ unit: u?.pcode ?? null });
    },
    [update],
  );

  const pickLevel = useCallback(
    (level: ViewState["admin"]) => {
      setUnit(null);
      update({ admin: level, unit: null });
    },
    [update],
  );

  async function copyLink() {
    await navigator.clipboard.writeText(window.location.href);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  const lang: Lang = view.lang;

  return (
    <ManifestProvider value={resolved}>
    <div className="shell">
      {resolved.problems.length > 0 && (
        // A manifest problem used to throw at module load, which killed the
        // build instead of degrading a request. Now the reader is told, in the
        // interface, what is wrong with what they are looking at. ROADMAP 0.10.
        <div className="manifest-banner" role="status">
          <strong>Heads up</strong>
          <ul>
            {resolved.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
          {resolved.source === "bundled" && (
            <p className="banner-source">
              Showing the manifest committed to the repository, not the published one.
            </p>
          )}
        </div>
      )}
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
          <AdminSwitcher lang={lang} level={view.admin} onChange={pickLevel} />
        </aside>

        <div className="map-wrap">
          <MapView view={view} onMove={(p) => update(p)} onSelectUnit={pickUnit} />
          <Legend layerId={view.layer} lang={lang} />
          <UnitReadout unit={unit} lang={lang} onClose={() => pickUnit(null)} />
        </div>
      </main>
    </div>
    </ManifestProvider>
  );
}
