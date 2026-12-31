"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";

import AdminSwitcher from "./AdminSwitcher";
import BackgroundSwitcher from "./BackgroundSwitcher";
import EmbedCode from "./EmbedCode";
import FloodCard from "./FloodCard";
import FloodPanel from "./FloodPanel";
import LayerPanel from "./LayerPanel";
import Legend from "./Legend";
import Link from "./Link";
import type { Camera, MapMove, MapTrouble, OpenMark } from "./MapView";
import Notices, { type LinkProblem } from "./Notices";
import Readout from "./Readout";
import SearchBox from "./SearchBox";
import ShareButton from "./ShareButton";
import { withBase } from "@/lib/base-path";
import { APART, around, CLOSE, OWN_MARKS } from "@/lib/flood-marks";
import { fullPlace, type FloodList, type FloodPlace } from "@/lib/floods";
import { LANGS, tr, type Lang } from "@/lib/i18n";
import { bundledManifest, type Layer } from "@/lib/manifest";
import { ManifestProvider } from "@/lib/manifest-context";
import { ZOOM, type Place } from "@/lib/places";
import { createSearch, type Hit } from "@/lib/search";
import type { CorePlaces } from "@/lib/server-data";
import { KRIO_ISSUES } from "@/lib/site";
import type { Unit } from "@/lib/units";
import {
  ALL_FLOODS,
  COUNTRY,
  DEFAULT_VIEW,
  parsePosition,
  parseView,
  serialiseView,
  type AdminLevelId,
  type Background,
  type ViewState,
} from "@/lib/url-state";
import { useLiveManifest } from "@/lib/use-live-manifest";
import { useVillages } from "@/lib/use-villages";

type MapComponent = typeof import("./MapView").default;

/** On github.io every project site of an owner shares one storage. */
const LANG_KEY = "slmap-lang";

function savedLang(): Lang | null {
  try {
    const v = localStorage.getItem(LANG_KEY);
    return LANGS.find((l) => l.id === v)?.id ?? null;
  } catch {
    return null; // storage is blocked; the choice just does not outlive the page
  }
}

/** The layer, if it is one that may not be shown on a business's page. */
const notForBusiness = (id: string | null): Layer | undefined =>
  bundledManifest.layers.find((l) => l.id === id && l.commercialUse === false);

const aim = (p: Place): Camera["to"] => ({ center: [p.lng, p.lat], zoom: ZOOM[p.kind] });
const aimAtFlood = (p: FloodPlace): Camera["to"] => ({
  mark: p,
  zoom: CLOSE[p.position],
});

export default function Explorer({
  units,
  places,
  floods,
  embed = false,
}: {
  units: Unit[];
  places: CorePlaces;
  floods: FloodList;
  /** In a frame on somebody else's page: the map, what is on it, and the way
   *  here. Nothing that belongs to the site around it. */
  embed?: boolean;
}) {
  const [view, setView] = useState<ViewState>(DEFAULT_VIEW);
  // Whether the position in `view` is one the reader chose, by moving the map
  // or by opening a link that names it. Until then it stays out of the URL,
  // so a link to a district frames that district on whatever screen opens it.
  const [positioned, setPositioned] = useState(false);
  // Whether the reader has gone somewhere since the page opened. The village
  // that a link names is looked up while they can already use the map, and
  // when it is found it must not take the map back from them.
  const movedOn = useRef(false);
  // Whether all of the country is on the map, as when the page has just been opened.
  const afar = useRef(false);
  // Null until the URL has been read, which happens in the browser.
  const [camera, setCamera] = useState<Camera | null>(null);
  // Its `id`, for whoever needs it at once, and whether the map has been there since. As
  // long as it has not, the position in `view` is the one before.
  const asked = useRef(0);
  const there = useRef(false);
  // What the reader has done about the mark that is open. For the next map too.
  const openMark = useRef<OpenMark | null>(null);
  const [dark, setDark] = useState(false);
  const { resolved, layerRead } = useLiveManifest();
  const [trouble, setTrouble] = useState<MapTrouble>({
    script: false,
    map: false,
    basemap: false,
    imagery: false,
    outlines: false,
    layer: false,
  });
  const [offline, setOffline] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [linkProblem, setLinkProblem] = useState<LinkProblem | null>(null);
  const { villages, status: villageStatus, load: loadVillages } = useVillages();

  const unitByCode = useMemo(() => new Map(units.map((u) => [u.pcode, u])), [units]);
  // Two licences, two lists, joined here and not before: see lib/places.ts.
  const core = useMemo(() => [...places.freetown, ...places.osm], [places]);
  const towns = useMemo(() => core.filter((p) => p.kind === "city" || p.kind === "town"), [core]);
  const all = useMemo(() => [...core, ...villages], [core, villages]);
  const placeById = useMemo(() => new Map(all.map((p) => [p.id, p])), [all]);
  const floodById = useMemo(() => new Map(floods.places.map((p) => [p.id, p])), [floods]);
  const search = useMemo(() => createSearch(units, all, floods.places), [units, all, floods]);

  const unit = (view.unit && unitByCode.get(view.unit)) || null;
  const place = (view.place && placeById.get(view.place)) || null;
  const flood = (view.floods && floodById.get(view.floods)) || null;

  const look = useCallback((to: Camera["to"]) => {
    asked.current += 1;
    there.current = false;
    setCamera({ id: asked.current, to });
  }, []);

  // --- read the URL, once -----------------------------------------------------
  // After that the page's state is the source of truth and the URL follows it.
  // Everything this effect depends on is made once, so it runs once.
  useEffect(() => {
    // Someone has put the address of this page into a frame, and not the code
    // that the page gives them. What their page gets is the map for a frame, or
    // it would have the satellite pictures and the layers that a business may
    // not use. Before anything else: there is no map without `camera`, and so
    // nothing of either has been asked for yet.
    if (!embed && window.self !== window.top) {
      window.location.replace(withBase("/embed/") + window.location.search);
      return;
    }
    const sp = new URLSearchParams(window.location.search);
    const v = parseView(sp);
    const at = parsePosition(sp);
    const flooded = v.floods ? floodById.get(v.floods) : undefined;
    if (flooded) v.unit = v.place = null; // there is one card
    else if (v.floods && v.floods !== ALL_FLOODS) {
      setLinkProblem({ type: "unknown", what: v.floods });
      v.floods = ALL_FLOODS;
    }
    // A link that says nothing about language opens in the reader's own. In a
    // frame, whoever wrote the page around it has chosen.
    if (!sp.has("lang") && !embed) v.lang = savedLang() ?? v.lang;
    // Not on a page that may be a business's: see lib/imagery.ts, and
    // `commercialUse` in the manifest.
    if (embed) {
      v.background = "map";
      if (notForBusiness(v.layer)) v.layer = null;
    }

    const area = v.unit ? unitByCode.get(v.unit) : undefined;
    if (area) {
      // An area can only be marked on the level that draws it.
      v.admin = area.level;
    } else if (v.unit) {
      setLinkProblem({ type: "unknown", what: v.unit });
      v.unit = null;
    }

    const known = v.place ? core.find((p) => p.id === v.place) : undefined;
    if (v.place && !known) {
      // Not one of the places that come with the page, so perhaps a village.
      const wanted = v.place;
      void loadVillages().then((list) => {
        const found = list?.find((p) => p.id === wanted);
        if (found) {
          if (!at && !movedOn.current) look(aim(found));
          return;
        }
        setLinkProblem(list ? { type: "unknown", what: wanted } : { type: "failed" });
        setView((now) => (now.place === wanted ? { ...now, place: null } : now));
      });
    }

    // A position in the link is where the sender was looking. It comes first.
    if (at) look({ center: [at.lng, at.lat], zoom: at.zoom });
    else if (flooded) look(aimAtFlood(flooded));
    else if (known) look(aim(known));
    else if (area) look({ bounds: area.bounds, besideCard: true });
    else look({ bounds: COUNTRY });
    setPositioned(at !== null);
    setView(v);
  }, [core, embed, floodById, look, loadVillages, unitByCode]);

  // --- keep the URL in step ------------------------------------------------------
  // replaceState, so that a pan does not add a step to the back button.
  const urlRead = camera !== null;
  const query = serialiseView(view, { position: positioned });
  useEffect(() => {
    if (!urlRead || embed) return;
    window.history.replaceState(null, "", withBase("/") + (query && `?${query}`));
  }, [query, urlRead, embed]);

  useEffect(() => {
    document.documentElement.lang = view.lang;
    // The rest of the site is in English.
    return () => {
      document.documentElement.lang = "en";
    };
  }, [view.lang]);

  // --- a map in the place of this one ----------------------------------------------
  // For other colours or another background the map is built again, and has to be told
  // where it was. When it is on its way, or has not come yet, `camera` still says where to.
  const position = useRef(view);
  position.current = view;
  const stay = useCallback(() => {
    const { lng, lat, zoom } = position.current;
    if (there.current) look({ center: [lng, lat], zoom });
  }, [look]);

  // --- light or dark, as the device is ---------------------------------------------
  useEffect(() => {
    const query = window.matchMedia("(prefers-color-scheme: dark)");
    setDark(query.matches);
    const changed = () => {
      // Over pictures it is the same map: see `key` below.
      if (position.current.background === "map") stay();
      setDark(query.matches);
    };
    query.addEventListener("change", changed);
    return () => query.removeEventListener("change", changed);
  }, [stay]);

  // --- on or off the network ---------------------------------------------------------
  const report = useCallback((t: Partial<MapTrouble>) => setTrouble((was) => ({ ...was, ...t })), []);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const failed = useRef(false);
  failed.current =
    trouble.script || trouble.basemap || trouble.imagery || trouble.outlines || trouble.layer;
  useEffect(() => {
    const changed = () => {
      setOffline(!navigator.onLine);
      // Back online: what failed is worth another try, without being asked.
      if (navigator.onLine && failed.current) retry();
    };
    setOffline(!navigator.onLine);
    window.addEventListener("online", changed);
    window.addEventListener("offline", changed);
    return () => {
      window.removeEventListener("online", changed);
      window.removeEventListener("offline", changed);
    };
  }, [retry]);

  // --- the map ------------------------------------------------------------------------
  // It and the library under it are most of the weight of the page, and they
  // need a browser to load in, so they are fetched there, after the rest. That
  // also makes them the likeliest thing to be lost on a bad connection.
  // next/dynamic takes the page down with them when they are; this does not.
  const [MapView, setMapView] = useState<MapComponent | null>(null);
  useEffect(() => {
    if (MapView) return;
    let live = true;
    import("./MapView").then(
      (m) => {
        if (!live) return;
        setMapView(() => m.default);
        report({ script: false });
      },
      (e: unknown) => {
        console.warn("[slmap] the map did not load", e);
        if (live) report({ script: true });
      },
    );
    return () => {
      live = false;
    };
  }, [MapView, attempt, report]);

  // --- what the reader can do ------------------------------------------------------------
  const change = useCallback((patch: Partial<ViewState>) => {
    if ("place" in patch) movedOn.current = true;
    setView((v) => ({ ...v, ...patch }));
  }, []);

  /** The marks of the floods as they are, and the card of none: there is one card,
   *  and something else is to be on it. */
  const noFlood = useCallback(() => position.current.floods && ALL_FLOODS, []);

  /** Select an area and frame it. */
  const goToUnit = useCallback(
    (pcode: string) => {
      const u = unitByCode.get(pcode);
      if (!u) return;
      change({ unit: u.pcode, admin: u.level, place: null, floods: noFlood() });
      setPositioned(false);
      look({ bounds: u.bounds, besideCard: true });
    },
    [change, look, noFlood, unitByCode],
  );

  /** Select the area the reader tapped. They are looking at it already. */
  const tapUnit = useCallback(
    (pcode: string | null) => {
      const u = pcode ? unitByCode.get(pcode) : undefined;
      change({ unit: u?.pcode ?? null, floods: noFlood(), ...(u && { place: null }) });
    },
    [change, noFlood, unitByCode],
  );

  /** Open the reports of one place, and go there. */
  const goToFlood = useCallback(
    (p: FloodPlace) => {
      change({ floods: p.id, unit: null, place: null });
      setPositioned(false);
      look(aimAtFlood(p));
    },
    [change, look],
  );

  /** The same for a mark that the reader tapped, which they are looking at. When it
   *  stands for several places, go closer, and away from what the card was about. */
  const tapFloods = useCallback(
    (found: FloodPlace[]) => {
      if (found.length > 1 && position.current.zoom < APART) {
        change({ floods: ALL_FLOODS, unit: null, place: null });
        setPositioned(true);
        look({ bounds: around(found), zoom: [OWN_MARKS, CLOSE.place] });
      } else change({ floods: found[0].id, unit: null, place: null });
    },
    [change, look],
  );

  /** Put the marks on the map, or take them off. A map that still has the whole
   *  country on it makes room for the legend, which is larger with them. Whoever is
   *  looking at a town stays there. */
  const showFloods = useCallback(
    (on: boolean) => {
      const { unit, place } = position.current;
      change({ floods: on ? ALL_FLOODS : null });
      if (on && afar.current && !positioned && !unit && !place) look({ bounds: COUNTRY });
    },
    [change, look, positioned],
  );

  const pick = useCallback(
    (hit: Hit) => {
      if (hit.type === "unit") return goToUnit(hit.unit.pcode);
      if (hit.type === "flood") return goToFlood(hit.flood);
      const { id } = hit.place;
      // With the marks on the map, a place that has one opens its reports.
      const marked = floods.places.find((p) => p.id === id || p.search === id);
      if (marked && position.current.floods) return goToFlood(marked);
      change({ place: id, unit: null, floods: noFlood() });
      setPositioned(false);
      look(aim(hit.place));
    },
    [change, floods, goToFlood, goToUnit, look, noFlood],
  );

  const goHome = useCallback(() => {
    change({ place: null, unit: null, floods: noFlood() });
    setPositioned(false);
    look({ bounds: COUNTRY });
  }, [change, look, noFlood]);

  const moved = useCallback(
    (m: MapMove) => {
      there.current = m.answered === asked.current;
      const [west, south, east, north] = COUNTRY;
      afar.current = m.shows([west, south]) && m.shows([east, north]);
      setView((v) => {
        // Once the place is off the screen the link is no longer about it.
        const left = (p: { lng: number; lat: number } | undefined) =>
          m.byReader && p !== undefined && !m.shows([p.lng, p.lat]);
        return {
          ...v,
          lng: m.lng,
          lat: m.lat,
          zoom: m.zoom,
          place: v.place && left(placeById.get(v.place)) ? null : v.place,
          floods: v.floods && left(floodById.get(v.floods)) ? ALL_FLOODS : v.floods,
        };
      });
      if (!m.byReader) return;
      movedOn.current = true;
      setPositioned(true);
    },
    [floodById, placeById],
  );

  const speak = useCallback(
    (lang: Lang) => {
      change({ lang });
      try {
        localStorage.setItem(LANG_KEY, lang);
      } catch {
        // See savedLang.
      }
    },
    [change],
  );

  /** Put something else under the map. */
  const lay = useCallback(
    (background: Background) => {
      if (background === position.current.background) return;
      stay();
      change({ background });
    },
    [change, stay],
  );

  // The card is far from the panels, for whoever goes through the page from one
  // control to the next. So the panel of the floods has a way to it, and closing it
  // leads back. To the switch, and not to the list, which a telephone may open when it
  // is given the focus. A frame has no panel, but it has the map.
  //
  // And a button that goes away when it is pressed takes the focus with it, unless
  // that is put on what came in its place.
  const heading = useRef<HTMLHeadingElement>(null);
  const floodSwitch = useRef<HTMLInputElement>(null);
  const focusOn = (el: HTMLElement | null) => el?.focus({ preventScroll: true });
  const theMap = () => document.querySelector<HTMLElement>(".map canvas");
  const closeFlood = () => {
    change({ floods: noFlood() });
    focusOn(floodSwitch.current ?? theMap());
  };
  const closeCard = () => {
    change({ unit: null, place: null });
    focusOn(theMap());
  };
  const toDistrict = (pcode: string) => {
    flushSync(() => goToUnit(pcode));
    focusOn(heading.current);
  };
  const toFlood = (p: FloodPlace) => {
    flushSync(() => goToFlood(p));
    focusOn(heading.current);
  };
  const floodsFromLegend = () => {
    showFloods(true);
    focusOn(floodSwitch.current);
  };

  const { lang } = view;
  // A link followed inside a frame would put a whole page into it.
  const newTab = embed ? "_blank" : undefined;

  const banner = resolved.problems.length > 0 && (
    // A manifest problem used to throw at module load, which killed the build
    // instead of degrading a request. Now the reader is told, in the interface,
    // what is wrong with what they are looking at. ROADMAP 0.10.
    <div className="manifest-banner" role="status">
      <strong>{tr("headsUp", lang)}</strong>
      <ul>
        {resolved.problems.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      {resolved.source === "bundled" && <p className="banner-source">{tr("bundled", lang)}</p>}
    </div>
  );

  const draft = lang === "kri" && (
    // Said on the page, not only in the source. ROADMAP 9.1.
    <p className="draft-note" role="note">
      {tr("krioDraft", lang)}{" "}
      <a href={KRIO_ISSUES} target={newTab}>
        {tr("krioCorrect", lang)} →
      </a>
    </p>
  );

  const map = (
    <main className="map-wrap">
      <div
        className="sketch"
        style={{ backgroundImage: `url(${withBase("/districts.svg")})` }}
      />
      {camera && MapView && (
        <MapView
          // Another set of colours is another map. Over pictures there is one.
          key={view.background === "map" ? (dark ? "dark" : "light") : view.background}
          camera={camera}
          admin={view.admin}
          unit={view.unit}
          layer={view.layer}
          place={place}
          floods={view.floods ? floods.places : null}
          flood={flood}
          openMark={openMark}
          units={units}
          towns={towns}
          lang={lang}
          dark={dark}
          background={view.background}
          attempt={attempt}
          framed={embed}
          onMove={moved}
          onSelectUnit={tapUnit}
          onTapFloods={tapFloods}
          onHome={goHome}
          onLayerRead={layerRead}
          onTrouble={report}
        />
      )}
      <div className="map-top">
        <Readout
          unit={unit}
          place={place}
          district={place ? unitByCode.get(place.district) : undefined}
          lang={lang}
          newTab={newTab}
          heading={heading}
          onDistrict={toDistrict}
          onClose={closeCard}
        />
        {flood && (
          <FloodCard
            key={flood.id}
            place={flood}
            list={floods}
            district={unitByCode.get(flood.district)}
            lang={lang}
            newTab={newTab}
            heading={heading}
            onPlace={toFlood}
            onDistrict={toDistrict}
            onClose={closeFlood}
          />
        )}
        {/* Always here, so that a screen reader is listening when it is filled.
            It says where the card is, and does not read all of it out. */}
        <p className="sr-only" role="status">
          {flood && tr("floodCard", lang, { name: fullPlace(flood) })}
        </p>
        <Notices
          lang={lang}
          offline={offline}
          trouble={trouble}
          link={linkProblem}
          newTab={newTab}
          onRetry={retry}
          onDismissLink={() => setLinkProblem(null)}
        />
        <noscript>
          {/* Written once, at build time, so always in English. */}
          <div className="notices">
            <p>
              The map and the search need JavaScript, which is switched off here or did not
              load.{" "}
              <Link href="/districts" target={newTab}>
                The sixteen districts
              </Link>{" "}
              and{" "}
              <Link href="/data" target={newTab}>
                the data
              </Link>{" "}
              can be read without it, and so can{" "}
              <Link href="/floods" target={newTab}>
                the floods that reports name
              </Link>
              .
            </p>
          </div>
        </noscript>
      </div>
      <Legend
        layerId={view.layer}
        floods={view.floods ? floods.places : null}
        lang={lang}
        onPictures={view.background !== "map"}
        framed={embed}
        onShowFloods={floodsFromLegend}
      />
    </main>
  );

  if (embed) {
    return (
      <ManifestProvider value={resolved}>
        <div className="shell">
          {banner}
          {map}
          {draft}
          <footer className="embed-bar">
            <strong>{tr("wordmark", lang)}</strong>
            <Link href={query ? `/?${query}` : "/"} target={newTab}>
              {tr("openFullMap", lang)} →
            </Link>
          </footer>
        </div>
      </ManifestProvider>
    );
  }

  return (
    <ManifestProvider value={resolved}>
      <div className="shell">
        {banner}
        <header className="topbar">
          <div className="brand">
            <h1 className="wordmark">{tr("wordmark", lang)}</h1>
            <p className="tagline">{tr("tagline", lang)}</p>
          </div>

          <SearchBox
            lang={lang}
            search={search}
            districts={unitByCode}
            towns={towns}
            villages={villageStatus}
            onType={loadVillages}
            onPick={pick}
          />

          <div className="topbar-actions">
            <div className="lang-switch" role="group" aria-label={tr("language", lang)}>
              {LANGS.map((l) => (
                <button
                  key={l.id}
                  type="button"
                  lang={l.id}
                  aria-pressed={lang === l.id}
                  className={lang === l.id ? "active" : ""}
                  onClick={() => speak(l.id)}
                >
                  {l.native}
                </button>
              ))}
            </div>
            <ShareButton lang={lang} />
          </div>
        </header>

        <div className="body">
          <aside className="sidebar" aria-label={tr("layers", lang)}>
            {draft}
            <FloodPanel
              lang={lang}
              places={floods.places}
              on={view.floods !== null}
              open={flood}
              control={floodSwitch}
              onSwitch={showFloods}
              onChoose={goToFlood}
              onRead={() => heading.current?.focus()}
            />
            <BackgroundSwitcher lang={lang} active={view.background} onSelect={lay} />
            <AdminSwitcher
              lang={lang}
              level={view.admin}
              units={units}
              selected={view.unit}
              onLevel={(admin: AdminLevelId | null) => change({ admin, unit: null })}
              onSelect={goToUnit}
            />
            <LayerPanel lang={lang} active={view.layer} onSelect={(layer) => change({ layer })} />
            <nav className="panel site-links" aria-label={tr("more", lang)}>
              <Link href="/districts">{tr("districts", lang)}</Link>
              <Link href="/data">{tr("download", lang)}</Link>
              <Link href="/data#sources">{tr("attribution", lang)}</Link>
              <Link href="/methods">{tr("allMethods", lang)}</Link>
              <Link href="/about">{tr("about", lang)}</Link>
            </nav>
            <div className="panel">
              <EmbedCode
                lang={lang}
                query={serialiseView(
                  { ...view, background: "map", layer: notForBusiness(view.layer) ? null : view.layer },
                  { position: positioned },
                )}
                pictures={view.background !== "map"}
                without={notForBusiness(view.layer)}
              />
            </div>
          </aside>

          {map}
        </div>
      </div>
    </ManifestProvider>
  );
}
