"use client";

/**
 * The map itself. It draws what it is given and reports what the reader does
 * to it. It decides nothing: which district is selected, where a link points
 * and what the URL says are Explorer's business.
 *
 * The camera is moved by request (`camera`, with a number that goes up each
 * time), never by comparing the position in the page's state with the one on
 * screen. The state is updated from the map, so a comparison means the map
 * chasing its own tail.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

import {
  addMissingIcon,
  BASEMAP,
  basemapSource,
  basemapStyle,
  COUNTRY_BORDER,
  FLOOD,
  FLOOD_NEAR,
  GROUND,
  IMAGERY,
  inkOn,
  LAST_OF_LAND,
  MAIN_TOWNS,
  OSM_CREDIT,
} from "@/lib/basemap";
import {
  around,
  asPoints,
  clearing,
  FREE_OF_THE_NAME,
  isClear,
  NAME_ON_TOWN,
  OWN_MARKS,
  ownMarks,
  townMarks,
  under,
  withName,
  zoomAbout,
  type Box,
  type Mark,
  type Point,
} from "@/lib/flood-marks";
import { fullPlace, type FloodPlace } from "@/lib/floods";
import type { Bounds, Position } from "@/lib/geo";
import { basemapUrl, cdnUrl, getLayer } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { gapTiles } from "@/lib/gaps";
import { loadCountry, loadOutlines } from "@/lib/outlines";
import { LAYER_OPACITY } from "@/lib/palettes";
import { PAST_THE_EDGE, Tiles } from "@/lib/tiles";
import type { Place } from "@/lib/places";
import { tr, type Lang } from "@/lib/i18n";
import { nameFits, type Unit } from "@/lib/units";
import { PAN_BOUNDS, ZOOM_RANGE, type AdminLevelId, type Background } from "@/lib/url-state";

/** A request to look at something. A new `id` is a new request. */
export interface Camera {
  id: number;
  to:
    | { center: Position; zoom: number }
    /** With `zoom`: no further off than the one, and no closer than the other. */
    | { bounds: Bounds; besideCard?: boolean; zoom?: [least: number, most: number] }
    /** The mark of a place, clear of the card and of all else that lies on the map. */
    | { mark: FloodPlace; zoom: number };
}

export interface MapMove {
  lng: number;
  lat: number;
  zoom: number;
  /** The reader did it, rather than the page. */
  byReader: boolean;
  /** The `id` of the last request that the map has begun with. */
  answered: number;
  shows: (p: Position) => boolean;
}

/** What the reader has done about the mark that is open. It is for a map in the place of
 *  this one too, with other colours or another background. */
export interface OpenMark {
  flood: FloodPlace;
  /** They have moved it behind something. */
  hidden: boolean;
  /** They have gone to where they are, and may have it in sight all the same. */
  left: boolean;
}

/** What is not working. Each stays true until it works again. */
export interface MapTrouble {
  /** This file, and the library that draws the map, did not arrive. */
  script: boolean;
  /** The browser cannot draw a map at all. */
  map: boolean;
  basemap: boolean;
  /** Some of the satellite pictures. */
  imagery: boolean;
  outlines: boolean;
  /** The data layer that was chosen. */
  layer: boolean;
}

interface Props {
  camera: Camera;
  admin: AdminLevelId | null;
  /** p-code of the selected unit. */
  unit: string | null;
  layer: string | null;
  place: Place | null;
  /** The places where floods were reported, or null when they are not shown. */
  floods: FloodPlace[] | null;
  /** The one of them that is open. */
  flood: FloodPlace | null;
  openMark: RefObject<OpenMark | null>;
  units: Unit[];
  /** Drawn in place of the background map when that cannot be loaded. */
  towns: Place[];
  lang: Lang;
  dark: boolean;
  /** What is under everything. Another one is another map: see `key` in Explorer. */
  background: Background;
  /** Goes up when the reader asks to try loading again. */
  attempt: number;
  /** On somebody else's page. */
  framed: boolean;
  onMove: (m: MapMove) => void;
  onSelectUnit: (pcode: string | null) => void;
  /** The places of the marks under a tap, the nearest first. */
  onTapFloods: (places: FloodPlace[]) => void;
  onHome: () => void;
  /** The start of a layer's file has been read: see lib/use-live-manifest.ts. */
  onLayerRead: (replaced: boolean) => void;
  onTrouble: (t: Partial<MapTrouble>) => void;
}

const ADMIN = "admin";
const ADMIN_LAND = "admin-land";
const ADMIN_FILL = "admin-fill";
const ADMIN_LINE = "admin-line";
const ADMIN_SELECTED = "admin-selected";
const NAMES = "admin-names";
const TOWNS = "fallback-towns";
const FLOODS = "floods";
const FLOODS_ON_TOP = "floods-on-top";
const FLOOD_NAMES = "flood-names";
const FLOOD_TOWNS = "flood-towns";
const DATA = "data-";
const UNKNOWN = "unknown";

/** Line weight by level: provinces read as structure, chiefdoms as texture. */
const LINE_WIDTH: Record<AdminLevelId, number> = { adm1: 1.6, adm2: 1.1, adm3: 0.6 };

/** How long the credit stays open by itself. OpenStreetMap asks for five
 *  seconds at the least. */
const CREDIT_MS = 8000;

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

/** ROADMAP 2.6. A camera flight is exactly the motion this setting exists to
 *  stop. Read at the moment of the move, so changing it needs no reload. */
const flight = () =>
  window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 900;

/** Room to leave around an area that is being framed. The card with its name
 *  is over the map already, and what it covers depends on the screen: put the
 *  area beside it where there is width for that, and under it on a phone. The
 *  legend is on the same side, unless it is a strip under the map. */
function padding(el: HTMLElement, besideCard = false): maplibregl.PaddingOptions {
  const room = { top: 24, right: 24, bottom: 36, left: 24 };
  const wrap = el.parentElement!;
  const card = besideCard ? wrap.querySelector<HTMLElement>(".unit-readout") : null;
  const legend = wrap.querySelector<HTMLElement>(".legend");
  const onMap = legend && legend.offsetTop < el.offsetTop + el.offsetHeight ? legend : null;
  const w = Math.max(card?.offsetWidth ?? 0, onMap?.offsetWidth ?? 0);
  if (w && el.clientWidth > w * 2) return { ...room, left: w + 32, right: 56 };
  return card
    ? { ...room, top: Math.min(card.offsetHeight + 20, el.clientHeight / 2) }
    : room;
}

/** What comes and goes on the map, and may cover some of it. */
const OVER_THE_MAP =
  ".unit-readout, .notices, .legend, .maplibregl-ctrl-attrib, .maplibregl-ctrl-scale";

/** What lies on the map, as boxes on it: these, and the buttons. The buttons come
 *  after the first look at the map, so they are not measured. */
function lying(el: HTMLElement): Box[] {
  const { left, top } = el.getBoundingClientRect();
  const wrap = el.parentElement!;
  const buttons = parseFloat(getComputedStyle(wrap).getPropertyValue("--buttons"));
  return [
    ...[...wrap.querySelectorAll(OVER_THE_MAP)].flatMap((e): Box[] => {
      const box = e.getBoundingClientRect();
      // There is an element for the notices also when there are none.
      if (!box.height) return [];
      return [[box.left - left, box.top - top, box.right - left, box.bottom - top]];
    }),
    [el.clientWidth - 52, 0, el.clientWidth, buttons],
  ];
}

const sizeOf = (el: HTMLElement) => ({ width: el.clientWidth, height: el.clientHeight });

/** The padding that puts a point there, and not in the middle. */
function towards(el: HTMLElement, { x, y }: { x: number; y: number }): maplibregl.PaddingOptions {
  const [right, down] = [2 * x - el.clientWidth, 2 * y - el.clientHeight];
  return {
    left: Math.max(0, right),
    right: Math.max(0, -right),
    top: Math.max(0, down),
    bottom: Math.max(0, -down),
  };
}

const pointOf = (p: FloodPlace): Position => [p.lng, p.lat];

/** A mark with a name over it. */
function pinOf(name: string, ...kinds: string[]): HTMLElement {
  const element = document.createElement("div");
  element.className = ["pin", ...kinds].join(" ");
  const label = document.createElement("span");
  label.textContent = name;
  element.append(label);
  // The card beside the map already says all this in words.
  element.setAttribute("aria-hidden", "true");
  return element;
}

const pin = (m: maplibregl.Map, at: Position, name: string, ...kinds: string[]) =>
  new maplibregl.Marker({ element: pinOf(name, ...kinds), anchor: "bottom" })
    .setLngLat(at)
    .addTo(m);

/** What the mark of a reported place takes up with its name. How wide that is, and in
 *  how many lines, depends on the style and on what letters the reader has. */
function whole(el: HTMLElement, p: FloodPlace): Box {
  const pin = pinOf(fullPlace(p), "flood");
  el.append(pin);
  const { offsetWidth: width, offsetHeight: height } = pin.firstElementChild as HTMLElement;
  pin.remove();
  return withName({ width, height });
}

/** Where on the map a mark has to go to be seen whole with its name, clear of all that
 *  lies on the map, and no further than that takes. Nothing when it is there. */
function aside(m: maplibregl.Map, el: HTMLElement, p: FloodPlace): Point | undefined {
  const [at, size, on, all] = [m.project(pointOf(p)), sizeOf(el), lying(el), whole(el, p)];
  if (isClear(at, size, on, all)) return;
  const to = clearing(size, on, all, at);
  // On a small screen it may never be clear, and is where it is best.
  if (Math.hypot(to.x - at.x, to.y - at.y) >= 1) return to;
}

function bringInSight(m: maplibregl.Map, el: HTMLElement, p: FloodPlace, duration: number): void {
  const to = aside(m, el, p);
  if (!to) return;
  const mark = pointOf(p);
  m.fitBounds([mark, mark], { padding: towards(el, to), maxZoom: m.getZoom(), duration });
}

/** A map whose zoom buttons and keys can be told about which point to zoom. A wheel, a
 *  double click and two fingers have one of their own. */
class SteeredMap extends maplibregl.Map {
  /** The point for making everything so many times as large, or none for the middle. */
  about?: (times: number) => Point | undefined;

  override easeTo(to: maplibregl.EaseToOptions, data?: { originalEvent?: Event }): this {
    const now = this.getZoom();
    const zoom = Math.max(this.getMinZoom(), Math.min(this.getMaxZoom(), to.zoom ?? now));
    // The arrow keys come this way too, with the zoom that there is.
    const about =
      data?.originalEvent && !to.around && zoom !== now ? this.about?.(2 ** (zoom - now)) : undefined;
    return super.easeTo(about ? { ...to, around: this.unproject([about.x, about.y]) } : to, data);
  }
}

/** How far from a mark a tap still means it. A finger covers more than a mouse. */
const reach = () => (window.matchMedia("(pointer: coarse)").matches ? 22 : 10);

/** A button under the zoom buttons that frames the country again. */
class HomeControl implements maplibregl.IControl {
  private el?: HTMLElement;
  readonly button = document.createElement("button");

  constructor(private onClick: () => void) {}

  onAdd(): HTMLElement {
    this.button.type = "button";
    this.button.className = "map-home";
    this.button.innerHTML =
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linejoin="round" aria-hidden="true"><path d="M1.5 8 8 2l6.5 6M3.5 6.5V14h9V6.5"/></svg>';
    this.button.addEventListener("click", this.onClick);
    this.el = document.createElement("div");
    this.el.className = "maplibregl-ctrl maplibregl-ctrl-group";
    this.el.append(this.button);
    return this.el;
  }

  onRemove(): void {
    this.button.removeEventListener("click", this.onClick);
    this.el?.remove();
  }
}

export default function MapView(props: Props) {
  const { camera, admin, unit, layer, place, floods, flood, openMark, towns } = props;
  const { lang, dark, background, attempt } = props;
  const manifest = useManifest();
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<SteeredMap | null>(null);
  const tiles = useRef<Tiles | null>(null);
  const [ready, setReady] = useState(false);
  /** The background is not coming, so the towns on it are drawn here. */
  const [bare, setBare] = useState(() => !basemapUrl(manifest));
  /** Which level's outlines are on the map right now, once they are. */
  const [drawn, setDrawn] = useState<AdminLevelId | null>(null);
  /** How many times the file of a layer was replaced while the page was open. */
  const [replacements, setReplacements] = useState(0);

  // The map is built once: building it again would throw away the reader's
  // position and every tile. What it needs from later renders is read through
  // this ref, so a handler always calls today's function and not the one that
  // existed when the map was made. ROADMAP 0.8.
  const now = useRef({ ...props, manifest });
  now.current = { ...props, manifest };

  /** The request that the map was built with, and the last one that it has begun with. */
  const builtWith = useRef(camera);
  const answered = useRef(camera.id);

  const ink = inkOn(dark, background);
  // Lines have to stand out from a picture, and only to divide up a map.
  const lineOpacity = background === "map" ? 0.55 : 0.85;

  // --- build the map --------------------------------------------------------
  useEffect(() => {
    const el = container.current;
    if (!el) return;
    const { manifest: m0, camera: first, dark: isDark, framed, lang: spoken } = now.current;

    const file = basemapUrl(m0);
    if (!file) {
      // Nothing is broken and readers are told nothing. This is for whoever
      // has just cloned the repository.
      console.info("[slmap] There is no background map here. `npm run basemap` makes one.");
    }

    // PMTiles: one file, read with HTTP range requests. No tile server to run,
    // patch, or pay for.
    const reader = new Tiles(file, !framed, (replaced) => {
      if (replaced) setReplacements((n) => n + 1);
      now.current.onLayerRead(replaced);
    });
    maplibregl.addProtocol("pmtiles", reader.load);

    let m: SteeredMap;
    try {
      m = new SteeredMap({
        container: el,
        style: basemapStyle(m0, isDark, now.current.background),
        ...("center" in first.to
          ? { center: first.to.center, zoom: first.to.zoom }
          : "bounds" in first.to
            ? {
                bounds: first.to.bounds,
                fitBoundsOptions: { padding: padding(el, first.to.besideCard) },
              }
            : {
                bounds: [pointOf(first.to.mark), pointOf(first.to.mark)] as [Position, Position],
                fitBoundsOptions: {
                  padding: towards(el, clearing(sizeOf(el), lying(el), whole(el, first.to.mark))),
                  maxZoom: first.to.zoom,
                },
              }),
        // Sierra Leone only. Don't let people wander into an empty world.
        maxBounds: PAN_BOUNDS,
        minZoom: 6,
        maxZoom: ZOOM_RANGE.max,
        attributionControl: false,
        // A tile that was drawn stays drawn. Asking for it again every ten
        // minutes, which is how long GitHub Pages vouches for a file, would
        // cost a reader who only left the page open.
        refreshExpiredTiles: false,
        // In the middle of an article, a finger or a wheel is on its way past.
        cooperativeGestures: framed,
        locale: {
          "CooperativeGesturesHandler.WindowsHelpText": tr("ctrlScroll", spoken),
          "CooperativeGesturesHandler.MacHelpText": tr("cmdScroll", spoken),
          "CooperativeGesturesHandler.MobileHelpText": tr("twoFingers", spoken),
        },
      });
    } catch (e) {
      // No WebGL: an old phone, or one that has turned it off. Thrown on, this
      // would take the search box and the links down with it.
      console.warn("[slmap] this browser cannot draw the map", e);
      now.current.onTrouble({ map: true });
      return () => maplibregl.removeProtocol("pmtiles");
    }

    // The link has the view of whoever sent it, whose screen may have been larger.
    // But not when they had it so on the map before this one.
    const { flood: opened } = now.current;
    const was = now.current.openMark.current;
    const theirs = was?.flood === opened && (was?.hidden || was?.left);
    if (opened && "center" in first.to && !theirs) bringInSight(m, el, opened, 0);

    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    m.addControl(new HomeControl(() => now.current.onHome()), "top-right");
    // Where they are stays on the device. It does not go into the link either,
    // until they move the map themselves. A browser asks about it in the name of
    // the page around a frame, which has nothing to do with it.
    if (!framed) {
      m.addControl(
        new maplibregl.GeolocateControl({ fitBoundsOptions: { maxZoom: 13 } }),
        "top-right",
      );
    }
    m.addControl(new maplibregl.ScaleControl({ maxWidth: 100, unit: "metric" }), "bottom-left");
    // On someone else's page the credit stays in sight where there is room for
    // it. Folded away it is a tap from here, and there it is a tap too many.
    m.addControl(new maplibregl.AttributionControl(framed ? {} : { compact: true }), "bottom-right");
    // Here it is open until it has been read, or until the map is moved. On a
    // phone it covers a fifth of what there is to see.
    let folding: ReturnType<typeof setTimeout> | undefined;
    if (!framed) {
      const credit = el.querySelector(".maplibregl-ctrl-attrib");
      for (const use of ["click", "focusin"]) {
        credit?.addEventListener(use, () => clearTimeout(folding));
      }
      m.once("idle", () => {
        folding = setTimeout(() => {
          credit?.classList.remove("maplibregl-compact-show");
          credit?.removeAttribute("open"); // which is what a screen reader goes by
        }, CREDIT_MS);
        // Not when the reader has asked to save data, and it is no matter if
        // it does not work out.
        const { connection } = navigator as { connection?: { saveData?: boolean } };
        if (!connection?.saveData) reader.keepCountry().catch(() => {});
      });
    }

    const report = (byReader: boolean) => {
      const c = m.getCenter();
      now.current.onMove({
        lng: c.lng,
        lat: c.lat,
        zoom: m.getZoom(),
        byReader,
        answered: answered.current,
        shows: (p) => m.getBounds().contains(p),
      });
    };

    // Not "load", which waits for the background's first tiles, and on a slow
    // connection keeps the districts off the map for as long as that takes.
    // When those tiles fail late it does not come at all.
    m.once("style.load", () => {
      setReady(true);
      report(false);
    });
    // Only a movement that began with the reader's hand carries the event
    // that began it. A flight we asked for does not.
    m.on("moveend", (e) => report(Boolean(e.originalEvent)));
    m.on("styleimagemissing", (e) =>
      addMissingIcon(m, e.id, inkOn(now.current.dark, now.current.background)),
    );

    m.on("error", (e) => {
      const { sourceId = "", tile } = e as unknown as { sourceId?: string; tile?: unknown };
      if (sourceId === BASEMAP && tile) {
        // In its place MapLibre takes the coarser tile, the next time it goes
        // over its tiles. This makes it do that now.
        m.setMinZoom(m.getMinZoom());
        // Beyond the border there is no other, so nothing has failed.
        if (e.error?.message === PAST_THE_EDGE) return;
      }
      // The layer's own tile did not come, and that is said for the layer.
      if (sourceId === UNKNOWN) return;
      // Without a listener MapLibre logs these; with one it does not.
      console.warn("[slmap]", e.error?.message ?? e);
      const { onTrouble } = now.current;
      if (sourceId === BASEMAP) {
        // One tile that is lost leaves a gap. When the file itself cannot be
        // read there is no background at all.
        if (!tile) setBare(true);
        onTrouble({ basemap: true });
      } else if (sourceId === IMAGERY) onTrouble({ imagery: true });
      else if (sourceId === ADMIN) onTrouble({ outlines: true });
      else if (sourceId.startsWith(DATA)) onTrouble({ layer: true });
    });
    m.on("sourcedata", (e) => {
      if (e.sourceId === BASEMAP && e.sourceDataType === "metadata") {
        setBare(false);
        now.current.onTrouble({ basemap: false });
      }
    });

    map.current = m;
    tiles.current = reader;
    return () => {
      clearTimeout(folding);
      m.remove();
      map.current = null;
      maplibregl.removeProtocol("pmtiles");
      // The next map may do without what this one could not get.
      now.current.onTrouble({ imagery: false, basemap: false });
    };
  }, []);

  // --- say what the controls are, in the reader's language ------------------
  useEffect(() => {
    const el = container.current;
    if (!el || !ready) return;
    const name = (selector: string, text: string) => {
      const target = el.querySelector(selector);
      target?.setAttribute("aria-label", text);
      target?.setAttribute("title", text);
    };
    name(".maplibregl-ctrl-zoom-in", tr("zoomIn", lang));
    name(".maplibregl-ctrl-zoom-out", tr("zoomOut", lang));
    name(".map-home", tr("wholeCountry", lang));
    name(".maplibregl-ctrl-geolocate", tr("findMe", lang));
    map.current?.getCanvas().setAttribute("aria-label", tr("mapLabel", lang));
  }, [lang, ready]);

  // --- go where the page asks ------------------------------------------------
  useEffect(() => {
    const m = map.current;
    const el = container.current;
    if (!m || !el || !ready || camera.id === answered.current) return;
    const { to } = camera;
    m.stop();
    // What came with it, a card or a legend, can have changed the height of the map.
    m.resize();
    // From here on. A movement that ends before was not for this.
    answered.current = camera.id;
    if ("center" in to) {
      m.flyTo({ center: to.center, zoom: to.zoom, duration: flight() });
    } else if ("bounds" in to) {
      const [least, most] = to.zoom ?? [0, 13];
      const seen = m.cameraForBounds(to.bounds, {
        padding: padding(el, to.besideCard),
        maxZoom: most,
      });
      if (seen) m.flyTo({ ...seen, zoom: Math.max(least, seen.zoom ?? 0), duration: flight() });
    } else {
      m.fitBounds([pointOf(to.mark), pointOf(to.mark)], {
        padding: towards(el, clearing(sizeOf(el), lying(el), whole(el, to.mark))),
        maxZoom: to.zoom,
        duration: flight(),
      });
    }
  }, [camera, ready]);

  // --- try again --------------------------------------------------------------
  // Before the effects that add sources, which run again too.
  const tried = useRef(attempt);
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || attempt === tried.current) return;
    tried.current = attempt;
    now.current.onTrouble({ basemap: false, imagery: false, outlines: false, layer: false });
    tiles.current?.forget();
    const url = basemapSource(now.current.manifest);
    if (url) m.getSource<maplibregl.VectorTileSource>(BASEMAP)?.setUrl(url);
    // Off the map and on again. Told to load again where it is, MapLibre 5.24
    // draws the pictures that never came, and throws because they are not there.
    const { layers, sources } = m.getStyle();
    const at = layers.findIndex((l) => l.id === IMAGERY);
    if (at >= 0) {
      m.removeLayer(IMAGERY);
      m.removeSource(IMAGERY);
      m.addSource(IMAGERY, sources[IMAGERY]);
      m.addLayer(layers[at], layers[at + 1]?.id);
    }
  }, [attempt, ready]);

  // --- a map of our own when there is no background -----------------------------
  // Offline, or with the tile server out of reach, the outlines alone are a
  // blank country. The page already has the towns, so it can still be a map.
  useEffect(() => {
    const m = map.current;
    // "Satellite" has no names on it to replace.
    if (!m || !ready || !bare || background === "satellite") return;
    m.addSource(TOWNS, {
      type: "geojson",
      data: {
        type: "FeatureCollection",
        features: towns.map((p) => ({
          type: "Feature",
          properties: { name: p.name, city: p.kind === "city" },
          geometry: { type: "Point", coordinates: [p.lng, p.lat] },
        })),
      },
      attribution: OSM_CREDIT,
    });
    m.addLayer(
      {
        id: TOWNS,
        type: "symbol",
        source: TOWNS,
        layout: {
          "icon-image": "townspot",
          "text-field": ["get", "name"],
          "text-font": ["Sans Regular"],
          "text-size": ["case", ["get", "city"], 13, 11.5],
          "text-variable-anchor": ["left", "right", "top", "bottom"],
          "text-radial-offset": 0.6,
          "text-justify": "auto",
          "symbol-sort-key": ["case", ["get", "city"], 0, 1],
        },
        paint: { "text-color": ink.text, "text-halo-color": ink.halo, "text-halo-width": 1.3 },
      },
      // In the place of the background's own, however late it is that they are missed.
      m.getLayer(FLOODS_ON_TOP) && FLOODS_ON_TOP,
    );
    return () => {
      if (!map.current) return;
      m.removeLayer(TOWNS);
      m.removeSource(TOWNS);
    };
  }, [background, bare, ready, towns, ink]);

  // --- administrative boundaries -----------------------------------------------
  // The join key for every number this project will ever publish. ROADMAP 2.4.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !admin) return;
    let live = true;

    const published = cdnUrl(manifest, manifest.admin.url);
    const isPublished = Boolean(published && !published.startsWith("https://data.example.org"));

    // Not until they can be tapped: a source has its data a moment before the
    // map has worked out which shape is where. Until then its tiles are the empty
    // ones, and count as loaded, so it takes one that has come since.
    let given = isPublished;
    const onData = (e: maplibregl.MapSourceDataEvent) => {
      const inTiles = e.tile || e.sourceDataType === "idle";
      if (given && inTiles && e.sourceId === ADMIN && e.isSourceLoaded) setDrawn(admin);
    };
    m.on("sourcedata", onData);

    if (isPublished) {
      // One PMTiles file on object storage, read with range requests.
      m.addSource(ADMIN, {
        type: "vector",
        url: `pmtiles://${published}`,
        // The p-code is the feature id, so what is highlighted is keyed on the
        // same thing every statistic is keyed on.
        promoteId: "pcode",
        attribution: manifest.admin.source,
      });
    } else {
      // The outlines committed to the repo. ROADMAP 1.4 replaces this.
      m.addSource(ADMIN, {
        type: "geojson",
        data: EMPTY,
        promoteId: "pcode",
        attribution: manifest.admin.source,
      });
      loadOutlines(admin).then(
        (outlines) => {
          if (!live) return;
          given = true;
          m.getSource<maplibregl.GeoJSONSource>(ADMIN)?.setData(outlines);
        },
        (e: unknown) => {
          if (!live) return;
          console.warn("[slmap] boundaries did not load", e);
          now.current.onTrouble({ outlines: true });
        },
      );
    }

    const from = {
      source: ADMIN,
      ...(isPublished
        ? { "source-layer": manifest.admin.levels.find((l) => l.id === admin)?.sourceLayer ?? admin }
        : {}),
    };
    // The land, under all of the background map: seen until that arrives, and
    // when it never does.
    m.addLayer(
      { id: ADMIN_LAND, type: "fill", ...from, paint: { "fill-color": ink.land } },
      m.getStyle().layers.find((l) => l.type !== "background")?.id,
    );
    // Close by, the border of OpenStreetMap and the government's lie some way
    // apart, and with both on the map nobody can say which one it is.
    if (m.getLayer(COUNTRY_BORDER)) m.setLayerZoomRange(COUNTRY_BORDER, 0, 9);

    // Lines and shades go under every name, or a border would be drawn through
    // the towns that lie on it.
    const below = m.getStyle().layers.find((l) => l.type === "symbol")?.id;
    const is = (state: string): maplibregl.ExpressionSpecification => [
      "boolean",
      ["feature-state", state],
      false,
    ];

    // An invisible fill is what makes a polygon clickable and hoverable.
    m.addLayer(
      {
        id: ADMIN_FILL,
        type: "fill",
        ...from,
        paint: {
          "fill-color": ink.accent,
          "fill-opacity": ["case", is("hover"), 0.18, is("selected"), 0.08, 0],
        },
      },
      below,
    );
    m.addLayer(
      {
        id: ADMIN_LINE,
        type: "line",
        ...from,
        paint: { "line-color": ink.line, "line-width": LINE_WIDTH[admin], "line-opacity": lineOpacity },
      },
      below,
    );
    m.addLayer(
      {
        id: ADMIN_SELECTED,
        type: "line",
        ...from,
        paint: {
          "line-color": ink.accent,
          "line-width": LINE_WIDTH[admin] + 1.8,
          "line-opacity": ["case", is("selected"), 1, 0],
        },
      },
      below,
    );

    // The names. Points of our own, one to a unit: a name placed by the
    // polygon is repeated in every tile the polygon crosses.
    m.addSource(NAMES, {
      type: "geojson",
      data: {
        type: "FeatureCollection",
        features: now.current.units
          .filter((u) => u.level === admin)
          .map((u) => ({
            type: "Feature",
            properties: { name: u.name, from: nameFits(u) },
            geometry: { type: "Point", coordinates: u.at },
          })),
      },
    });
    m.addLayer(
      {
        id: NAMES,
        type: "symbol",
        source: NAMES,
        ...(admin === "adm3" ? { minzoom: 8.5 } : {}),
        filter: [">=", ["zoom"], ["get", "from"]],
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Sans Medium"],
          "text-size": ["interpolate", ["linear"], ["zoom"], 6, 10, 10, 14],
          // Capitals set apart, as an atlas does it, so that Kenema the district
          // is not taken for Kenema the town.
          "text-transform": "uppercase",
          "text-letter-spacing": 0.12,
          "text-max-width": 7,
          "text-padding": 6,
          // The middle of the area, or a line higher or lower when a town is
          // there. No further, and not to the side: it would be next door.
          "text-variable-anchor": ["center", "bottom", "top"],
          "text-radial-offset": 1.8,
        },
        paint: {
          "text-color": ink.area,
          "text-halo-color": ink.halo,
          "text-halo-width": 1.6,
          // Once one unit fills the screen its name is in the way. The wards
          // of Freetown are so small that this comes later for them.
          "text-opacity": [
            "interpolate",
            ["linear"],
            ["zoom"],
            ...[11, 0.95],
            ...[12.5, ["case", [">", ["get", "from"], 9.5], 0.95, 0]],
            ...[14, 0],
          ] as unknown as maplibregl.ExpressionSpecification,
        },
      },
      // Freetown before "Western Area Urban": MapLibre finds room for the last
      // layer first.
      [FLOOD_NAMES, MAIN_TOWNS, TOWNS].find((id) => m.getLayer(id)),
    );

    return () => {
      live = false;
      m.off("sourcedata", onData);
      setDrawn(null);
      if (!map.current) return;
      if (m.getLayer(COUNTRY_BORDER)) m.setLayerZoomRange(COUNTRY_BORDER, 0, 24);
      for (const id of [NAMES, ADMIN_SELECTED, ADMIN_LINE, ADMIN_FILL, ADMIN_LAND]) {
        if (m.getLayer(id)) m.removeLayer(id);
      }
      for (const id of [NAMES, ADMIN]) m.removeSource(id);
    };
  }, [admin, ready, manifest, ink, lineOpacity, attempt]);

  // --- the floods that reports name -----------------------------------------------
  // Over any layer, and so over the names of the districts, and under those of the
  // main towns.
  const marks = useMemo(
    () => floods && { own: ownMarks(floods, towns), towns: townMarks(floods, towns) },
    [floods, towns],
  );
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !marks) return;
    // Their positions are from OpenStreetMap, whatever is under them.
    m.addSource(FLOODS, {
      type: "geojson",
      attribution: OSM_CREDIT,
      data: asPoints(marks.own, ({ town, apart, places: [p] }) => ({
        id: p.id,
        name: fullPlace(p),
        icon: p.position === "place" ? FLOOD : FLOOD_NEAR,
        ...(town && { town }),
        ...(apart && { apart }),
        // A town has its name under its mark, and so all that is in one other than
        // Freetown waits until there is room for both.
        from: p.position === "town" ? 99 : p.town && p.town !== "Freetown" ? 13 : OWN_MARKS,
      })),
    });
    m.addSource(FLOOD_TOWNS, {
      type: "geojson",
      attribution: OSM_CREDIT,
      data: asPoints(marks.towns, ({ town, places: [p, ...rest] }) => ({
        name: town,
        // When it stands for one place, it goes when that is open.
        ...(rest.length ? {} : { id: p.id }),
      })),
    });
    const before = [MAIN_TOWNS, TOWNS].find((id) => m.getLayer(id));
    const town: maplibregl.ExpressionSpecification = ["coalesce", ["get", "town"], ""];
    const icon = {
      "icon-image": ["get", "icon"],
      "icon-size": [
        "interpolate",
        ["linear"],
        ["zoom"],
        // A town's is as large as it was a moment before, when it was the only one.
        ...[10, ["case", ["has", "town"], 0.95, 0.7]],
        ...[13, 1],
        ...[15, 1.15],
      ],
      "icon-offset": ["get", "off"],
      // Every one of them is there.
      "icon-allow-overlap": true,
    } as unknown as maplibregl.SymbolLayerSpecification["layout"];
    m.addLayer(
      {
        id: FLOOD_NAMES,
        type: "symbol",
        source: FLOODS,
        minzoom: OWN_MARKS,
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Sans Medium"],
          "text-size": 12,
          "text-variable-anchor": ["left", "right", "top", "bottom"],
          // Free of its own mark, which grows, or there would be no room for it.
          "text-radial-offset": ["interpolate", ["linear"], ["zoom"], 10, 1, 13, 1.25, 15, 1.4],
          "text-justify": "auto",
          "text-max-width": 9,
        },
        paint: { "text-color": ink.report, "text-halo-color": ink.halo, "text-halo-width": 1.5 },
      },
      before,
    );
    m.addLayer(
      {
        id: FLOODS,
        type: "symbol",
        source: FLOODS,
        minzoom: OWN_MARKS,
        layout: {
          ...icon,
          // A picture has no names but these.
          "text-field":
            background === "satellite"
              ? town
              : ["step", ["zoom"], town, FREE_OF_THE_NAME, ["case", ["has", "apart"], "", town]],
          "text-font": ["Sans Medium"],
          "text-size": 13.5,
          "text-optional": true,
          "symbol-sort-key": ["case", ["has", "town"], 0, 1],
        },
        paint: { "text-color": ink.text, "text-halo-color": ink.halo, "text-halo-width": 1.3 },
      },
      before,
    );
    // The names of the main towns come before them, or the marks in the middle of
    // Freetown would drive its name away. And so they are drawn once more, over it.
    m.addLayer({
      id: FLOODS_ON_TOP,
      type: "symbol",
      source: FLOODS,
      minzoom: OWN_MARKS,
      layout: { ...icon, "icon-ignore-placement": true },
    });
    m.addLayer({
      id: FLOOD_TOWNS,
      type: "symbol",
      source: FLOOD_TOWNS,
      maxzoom: OWN_MARKS,
      layout: {
        "icon-image": FLOOD,
        "icon-size": 0.95,
        "icon-allow-overlap": true,
        // While it lies on the town's dot, it must not drive the name away that is
        // beside the dot.
        "icon-ignore-placement": ["step", ["zoom"], true, NAME_ON_TOWN, false],
        "icon-offset": ["step", ["zoom"], ["literal", [0, 0]], NAME_ON_TOWN, ["get", "off"]],
        // The background map does not name every town yet. Where it does, this is in
        // the same place, and so the map leaves its own out.
        "text-field": ["step", ["zoom"], "", NAME_ON_TOWN, ["get", "name"]],
        "text-font": ["Sans Medium"],
        "text-size": 13.5,
        "text-optional": true,
      },
      paint: { "text-color": ink.text, "text-halo-color": ink.halo, "text-halo-width": 1.3 },
    });
    if (m.getLayer(NAMES)) m.moveLayer(NAMES, FLOOD_NAMES);
    return () => {
      if (!map.current) return;
      for (const id of [FLOOD_TOWNS, FLOODS_ON_TOP, FLOODS, FLOOD_NAMES]) m.removeLayer(id);
      for (const id of [FLOOD_TOWNS, FLOODS]) m.removeSource(id);
    };
  }, [background, marks, ready, ink]);

  // --- mark the one that is open ---------------------------------------------------
  // With its name, as the place that a reader looked for, and in place of its mark.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !marks) return;
    const other: maplibregl.ExpressionSpecification = ["!=", ["get", "id"], flood?.id ?? ""];
    for (const id of [FLOODS, FLOODS_ON_TOP, FLOOD_TOWNS]) m.setFilter(id, other);
    m.setFilter(FLOOD_NAMES, ["all", other, [">=", ["zoom"], ["get", "from"]]]);
    if (!flood) return;
    const near = flood.position === "place" ? [] : ["near"];
    const marker = pin(m, pointOf(flood), fullPlace(flood), "flood", ...near);
    return () => {
      marker.remove();
    };
  }, [flood, marks, ready]);

  // --- and keep it in sight -----------------------------------------------------------
  // The card opens over the map, a notice comes, somebody unfolds the credit or turns
  // the phone: whenever what lies on the map is another size, the mark steps aside. And
  // the zoom buttons and keys keep it there. Not when the reader has moved it behind
  // something, or has gone to where they are, until they ask for a place again.
  useEffect(() => {
    const m = map.current;
    const el = container.current;
    if (!flood) openMark.current = null;
    if (!m || !el || !ready || !flood) return;
    // On a map in the place of another one it is as it was there.
    if (builtWith.current !== camera || openMark.current?.flood !== flood) {
      openMark.current = { flood, hidden: false, left: false };
    }
    const mark = openMark.current;
    m.about = (times) => {
      const [at, size, on] = [m.project(pointOf(flood)), sizeOf(el), lying(el)];
      if (mark.left || !isClear(at, size, on)) return;
      return zoomAbout(times, at, size, on, whole(el, flood));
    };
    /** Something changed while the map was moving. */
    let due = false;
    const look = () => {
      due = m.isMoving();
      if (!due && !mark.hidden && !mark.left) bringInSight(m, el, flood, flight());
    };
    const moved = (e: maplibregl.MapLibreEvent & { geolocateSource?: boolean }) => {
      if (e.originalEvent) mark.hidden = aside(m, el, flood) !== undefined;
      if (e.geolocateSource) mark.left = true;
      if (due) look();
    };
    const sizes = new ResizeObserver(look);
    for (const e of el.parentElement!.querySelectorAll(OVER_THE_MAP)) sizes.observe(e);
    m.on("resize", look);
    m.on("moveend", moved);
    return () => {
      sizes.disconnect();
      m.about = undefined;
      m.off("resize", look);
      m.off("moveend", moved);
    };
  }, [camera, flood, openMark, ready]);

  // --- what the pointer is on, and what a tap means ----------------------------------
  // One rule for both, so that what is lit up is what a click would open: a mark, or
  // else the area that is under it. In a layout effect, so that `data-drawn` does not
  // promise it a moment too soon.
  useLayoutEffect(() => {
    const m = map.current;
    const el = container.current;
    if (!m || !el || !ready) return;
    let hovered: string | number | undefined;

    const from = {
      source: ADMIN,
      ...(m.getSource(ADMIN)?.type === "vector" ? { sourceLayer: drawn ?? undefined } : {}),
    };
    const light = (id: string | number | undefined) => {
      if (id === hovered || !m.getSource(ADMIN)) return;
      if (hovered !== undefined) m.setFeatureState({ ...from, id: hovered }, { hover: false });
      if (id !== undefined) m.setFeatureState({ ...from, id }, { hover: true });
      hovered = id;
    };
    /** On the name of the one that is open, which is over all that is near it. */
    const onName = (tap: maplibregl.Point) => {
      const name = el.querySelector(".pin.flood span")?.getBoundingClientRect();
      const { left, top } = el.getBoundingClientRect();
      const [x, y] = [left + tap.x, top + tap.y];
      return name && x >= name.left && x <= name.right && y >= name.top && y <= name.bottom;
    };
    const marksAt = (tap: maplibregl.Point) => {
      if (flood && onName(tap)) return [{ places: [flood] }];
      const zoom = m.getZoom();
      const seen: Mark[] = (zoom < OWN_MARKS ? marks?.towns : marks?.own) ?? [];
      const at = seen
        .filter(({ places: [p, ...rest] }) => p !== flood || rest.length)
        .map((mark) => {
          const { x, y } = m.project(mark.at);
          return { x, y: zoom < NAME_ON_TOWN ? y : y + mark.down, places: mark.places };
        });
      // The one that is open is on its point, whatever else is.
      if (flood) {
        const { x, y } = m.project([flood.lng, flood.lat]);
        at.push({ x, y, places: [flood] });
      }
      return under(tap, at, reach());
    };
    /** All of them, when the map can go to where each place has its own mark. A finger
     *  is also on Makeni and Bumbuna at once, and then it is the nearer. */
    const meant = (found: { places: FloodPlace[] }[]) => {
      const all = found.flatMap(({ places }) => places);
      const seen = m.cameraForBounds(around(all), { padding: padding(el) });
      return (seen?.zoom ?? 0) < OWN_MARKS ? found[0].places : all;
    };
    const areaAt = (tap: maplibregl.Point) =>
      drawn ? m.queryRenderedFeatures(tap, { layers: [ADMIN_FILL] })[0] : undefined;

    const over = (e: maplibregl.MapMouseEvent) => {
      const mark = marksAt(e.point).length > 0;
      const area = mark ? undefined : areaAt(e.point)?.id;
      light(area);
      m.getCanvas().style.cursor = mark || area !== undefined ? "pointer" : "";
    };
    const out = () => light(undefined);
    // One listener for the whole map, so that a tap on the sea lets go.
    // Not while there are no areas, or it would let go of what a tap may be on.
    const click = (e: maplibregl.MapMouseEvent) => {
      const found = marksAt(e.point);
      if (found.length) now.current.onTapFloods(meant(found));
      else if (drawn) {
        now.current.onSelectUnit((areaAt(e.point)?.properties.pcode as string) ?? null);
      }
    };

    m.on("mousemove", over);
    m.on("mouseout", out);
    m.on("click", click);
    return () => {
      m.off("mousemove", over);
      m.off("mouseout", out);
      m.off("click", click);
      if (map.current) light(undefined);
    };
  }, [drawn, flood, marks, ready]);

  // --- mark the selected unit -----------------------------------------------------
  useEffect(() => {
    const m = map.current;
    if (!m || !drawn || !unit) return;
    const feature = {
      source: ADMIN,
      ...(m.getSource(ADMIN)?.type === "vector" ? { sourceLayer: drawn } : {}),
      id: unit,
    };
    m.setFeatureState(feature, { selected: true });
    return () => {
      if (map.current && m.getSource(ADMIN)) m.setFeatureState(feature, { selected: false });
    };
  }, [unit, drawn]);

  // --- mark the place the reader looked for ------------------------------------------
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !place) return;
    const marker = pin(m, [place.lng, place.lat], place.name);
    return () => {
      marker.remove();
    };
  }, [place, ready]);

  // --- draw the chosen data layer ----------------------------------------------------
  // And once more when its file was replaced, or some of its tiles would be of
  // the new month and the rest of the old one.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !layer) return;
    const chosen = getLayer(manifest, layer);
    // A pending layer has no URL yet — the panel says so.
    if (!chosen || chosen.status !== "ready" || !chosen.url) return;

    const id = `${DATA}${chosen.id}`;
    const url = cdnUrl(manifest, chosen.url)!;
    // Under the outlines, and under every name: data that hides what the place
    // is called cannot be read.
    const below = m.getLayer(ADMIN_FILL)
      ? ADMIN_FILL
      : m.getStyle().layers.find((l) => l.type === "symbol")?.id;

    if (chosen.kind === "raster") {
      m.addSource(id, {
        type: "raster",
        url: `pmtiles://${url}`,
        tileSize: 256,
        attribution: chosen.citation ?? undefined,
      });
      m.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": LAYER_OPACITY } }, below);
    } else {
      m.addSource(id, { type: "vector", url: `pmtiles://${url}` });
      m.addLayer(
        {
          id,
          type: "fill",
          source: id,
          "source-layer": chosen.sourceLayer ?? chosen.id,
          paint: {
            "fill-color": ["interpolate", ["linear"], ["get", "value"], 0, "#dbeafe", 1, "#1d4ed8"],
            "fill-opacity": 0.7,
          },
        },
        below,
      );
    }
    return () => {
      if (!map.current) return;
      m.removeLayer(id);
      m.removeSource(id);
      now.current.onTrouble({ layer: false });
    };
  }, [layer, ready, manifest, attempt, replacements]);

  // --- and lines where it cannot say ---------------------------------------------------
  // Not for every layer: where a gap is an answer, the land is what should be
  // there. Nor over the pictures, which the reader chose to see.
  const chosen = background === "map" && layer ? getLayer(manifest, layer) : undefined;
  const withGaps =
    chosen?.status === "ready" && chosen.kind === "raster" && chosen.legend?.unknown
      ? cdnUrl(manifest, chosen.url)
      : null;
  useEffect(() => {
    const m = map.current;
    const reader = tiles.current;
    if (!m || !reader || !ready || !withGaps) return;
    let live = true;
    // The outlines of the page, and not the source above, which is not there
    // for a reader who has switched the boundaries off.
    loadCountry().then(
      (country) => {
        if (!live) return;
        maplibregl.addProtocol(
          UNKNOWN,
          gapTiles(country, GROUND[dark ? "dark" : "light"].unknown, (...tile) =>
            reader.drawnAt(withGaps, ...tile),
          ),
        );
        const { layers } = m.getStyle();
        const under = layers.findLastIndex(
          (l) => l.type === "background" || l.id === ADMIN_LAND || l.id === LAST_OF_LAND,
        );
        m.addSource(UNKNOWN, {
          type: "raster",
          tiles: [`${UNKNOWN}://{z}/{x}/{y}`],
          tileSize: 256,
          maxzoom: ZOOM_RANGE.max,
        });
        m.addLayer({ id: UNKNOWN, type: "raster", source: UNKNOWN }, layers[under + 1]?.id);
      },
      (e: unknown) => {
        if (!live) return;
        console.warn("[slmap] the country's outline did not load", e);
        now.current.onTrouble({ outlines: true });
      },
    );
    return () => {
      live = false;
      maplibregl.removeProtocol(UNKNOWN);
      if (!map.current || !m.getLayer(UNKNOWN)) return;
      m.removeLayer(UNKNOWN);
      m.removeSource(UNKNOWN);
    };
  }, [withGaps, ready, dark, attempt, replacements]);

  return (
    <div
      ref={container}
      // The map is another one for another background, so this never changes.
      className={background === "map" ? "map" : "map on-pictures"}
      data-ready={ready}
      data-drawn={drawn ?? ""}
    />
  );
}
