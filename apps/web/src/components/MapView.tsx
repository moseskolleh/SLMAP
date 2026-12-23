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
import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

import {
  addMissingIcon,
  BASEMAP,
  basemapSource,
  basemapStyle,
  COUNTRY_BORDER,
  GROUND,
  IMAGERY,
  inkOn,
  LAST_OF_LAND,
  LAYER_OPACITY,
  MAIN_TOWNS,
  OSM_CREDIT,
} from "@/lib/basemap";
import type { Bounds, Position } from "@/lib/geo";
import { basemapUrl, cdnUrl, getLayer } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { loadCountry, loadOutlines } from "@/lib/outlines";
import { PAST_THE_EDGE, Tiles } from "@/lib/tiles";
import type { Place } from "@/lib/places";
import { tr, type Lang } from "@/lib/i18n";
import { nameFits, type Unit } from "@/lib/units";
import { PAN_BOUNDS, ZOOM_RANGE, type AdminLevelId, type Background } from "@/lib/url-state";

/** A request to look at something. A new `id` is a new request. */
export interface Camera {
  id: number;
  to: { center: Position; zoom: number } | { bounds: Bounds; besideCard?: boolean };
}

export interface MapMove {
  lng: number;
  lat: number;
  zoom: number;
  /** The reader did it, rather than the page. */
  byReader: boolean;
  shows: (p: Position) => boolean;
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
 *  area beside it where there is width for that, and under it on a phone. */
function padding(el: HTMLElement, besideCard = false): maplibregl.PaddingOptions {
  const room = { top: 24, right: 24, bottom: 36, left: 24 };
  const card = besideCard ? el.parentElement?.querySelector<HTMLElement>(".unit-readout") : null;
  if (!card) return room;
  const { offsetWidth: w, offsetHeight: h } = card;
  return el.clientWidth > w * 2
    ? { ...room, left: w + 32, right: 56 }
    : { ...room, top: Math.min(h + 20, el.clientHeight / 2) };
}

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
  const { camera, admin, unit, layer, place, towns, lang, dark, background, attempt } = props;
  const manifest = useManifest();
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const tiles = useRef<Tiles | null>(null);
  const [ready, setReady] = useState(false);
  /** The background is not coming, so the towns on it are drawn here. */
  const [bare, setBare] = useState(() => !basemapUrl(manifest));
  /** Which level's outlines are on the map right now, once they are. */
  const [drawn, setDrawn] = useState<AdminLevelId | null>(null);
  /** Which data layer is, once something of it is. */
  const [painted, setPainted] = useState<string | null>(null);
  /** How many times the file of a layer was replaced while the page was open. */
  const [replacements, setReplacements] = useState(0);

  // The map is built once: building it again would throw away the reader's
  // position and every tile. What it needs from later renders is read through
  // this ref, so a handler always calls today's function and not the one that
  // existed when the map was made. ROADMAP 0.8.
  const now = useRef({ ...props, manifest });
  now.current = { ...props, manifest };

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

    let m: maplibregl.Map;
    try {
      m = new maplibregl.Map({
        container: el,
        style: basemapStyle(m0, isDark, now.current.background),
        ...("bounds" in first.to
          ? {
              bounds: first.to.bounds,
              fitBoundsOptions: { padding: padding(el, first.to.besideCard) },
            }
          : { center: first.to.center, zoom: first.to.zoom }),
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
  const answered = useRef(camera.id);
  useEffect(() => {
    const m = map.current;
    const el = container.current;
    if (!m || !el || !ready || camera.id === answered.current) return;
    answered.current = camera.id;
    const { to } = camera;
    if ("bounds" in to) {
      m.fitBounds(to.bounds, {
        padding: padding(el, to.besideCard),
        maxZoom: 13,
        duration: flight(),
      });
    } else {
      m.flyTo({ center: to.center, zoom: to.zoom, duration: flight() });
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
    m.addLayer({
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
    });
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
    // map has worked out which shape is where.
    let given = isPublished;
    const onData = (e: maplibregl.MapSourceDataEvent) => {
      if (given && e.sourceId === ADMIN && e.isSourceLoaded) setDrawn(admin);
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
      [MAIN_TOWNS, TOWNS].find((id) => m.getLayer(id)),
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

  // --- hover and click on a boundary --------------------------------------------
  useEffect(() => {
    const m = map.current;
    if (!m || !drawn) return;
    let hovered: string | number | undefined;

    const from = {
      source: ADMIN,
      ...(m.getSource(ADMIN)?.type === "vector" ? { sourceLayer: drawn } : {}),
    };
    const hover = (id: string | number | undefined) => {
      if (id === hovered || !m.getSource(ADMIN)) return;
      if (hovered !== undefined) m.setFeatureState({ ...from, id: hovered }, { hover: false });
      if (id !== undefined) m.setFeatureState({ ...from, id }, { hover: true });
      hovered = id;
      m.getCanvas().style.cursor = id === undefined ? "" : "pointer";
    };
    const over = (e: maplibregl.MapLayerMouseEvent) => hover(e.features?.[0]?.id);
    const out = () => hover(undefined);
    const click = (e: maplibregl.MapMouseEvent) => {
      // One listener for the whole map, so that a tap on the sea lets go.
      const hit = m.queryRenderedFeatures(e.point, { layers: [ADMIN_FILL] })[0];
      now.current.onSelectUnit((hit?.properties.pcode as string | undefined) ?? null);
    };

    m.on("mousemove", ADMIN_FILL, over);
    m.on("mouseleave", ADMIN_FILL, out);
    m.on("click", click);
    return () => {
      m.off("mousemove", ADMIN_FILL, over);
      m.off("mouseleave", ADMIN_FILL, out);
      m.off("click", click);
    };
  }, [drawn]);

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
    const pin = document.createElement("div");
    pin.className = place.approximate ? "pin approximate" : "pin";
    const name = document.createElement("span");
    name.textContent = place.name;
    pin.append(name);
    // The card beside the map already says all this in words.
    pin.setAttribute("aria-hidden", "true");
    const marker = new maplibregl.Marker({ element: pin, anchor: "bottom" })
      .setLngLat([place.lng, place.lat])
      .addTo(m);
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
    const onTile = (e: maplibregl.MapSourceDataEvent) => {
      if (e.sourceId === id && e.tile) setPainted(chosen.id);
    };
    m.on("sourcedata", onTile);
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
      m.off("sourcedata", onTile);
      setPainted(null);
      if (!map.current) return;
      m.removeLayer(id);
      m.removeSource(id);
      now.current.onTrouble({ layer: false });
    };
  }, [layer, ready, manifest, attempt, replacements]);

  // --- and a grey where it cannot say ------------------------------------------------
  // What a layer lets through where it has a value near the middle of its ramp
  // looks like the land itself, and a gap that nobody could see into would be
  // taken for a usual month. Not every layer: where a gap is an answer, the land
  // is what should be there. Nor over the pictures, which are dark, and which
  // the reader chose to see. And not before some of the layer is on the map: a
  // file that does not come says nothing about the ground.
  const cannotSay =
    background === "map" &&
    painted !== null &&
    Boolean(getLayer(manifest, painted)?.legend?.unknown);
  useEffect(() => {
    const m = map.current;
    if (!m || !cannotSay) return;
    let live = true;
    // The outlines of the page, and not the source above, which is not there
    // for a reader who has switched the boundaries off.
    loadCountry().then(
      (country) => {
        if (!live) return;
        const { layers } = m.getStyle();
        const under = layers.findLastIndex(
          (l) => l.type === "background" || l.id === ADMIN_LAND || l.id === LAST_OF_LAND,
        );
        m.addSource(UNKNOWN, { type: "geojson", data: country });
        m.addLayer(
          {
            id: UNKNOWN,
            type: "fill",
            source: UNKNOWN,
            paint: { "fill-color": GROUND[dark ? "dark" : "light"].unknown },
          },
          layers[under + 1]?.id,
        );
      },
      (e: unknown) => {
        if (!live) return;
        console.warn("[slmap] the country's outline did not load", e);
        now.current.onTrouble({ outlines: true });
      },
    );
    return () => {
      live = false;
      if (!map.current || !m.getLayer(UNKNOWN)) return;
      m.removeLayer(UNKNOWN);
      m.removeSource(UNKNOWN);
    };
  }, [cannotSay, dark, attempt]);

  return <div ref={container} className="map" data-ready={ready} data-drawn={drawn ?? ""} />;
}
