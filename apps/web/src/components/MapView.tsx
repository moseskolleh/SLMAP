"use client";

import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";
import { layers as pmLayers, namedFlavor } from "@protomaps/basemaps";
import "maplibre-gl/dist/maplibre-gl.css";

import { basemapUrl, cdnUrl, getLayer, levelBlocked, usingDemoBasemap } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import { withBase } from "@/lib/base-path";
import type { AdminLevelId, ViewState } from "@/lib/url-state";

/** What a click on a boundary hands back. COD-AB gives every unit a p-code;
 *  `pcode` is nullable only as a guard against a feature without one. */
export interface AdminUnit {
  pcode: string | null;
  name: string;
  level: AdminLevelId;
}

interface Props {
  view: ViewState;
  onMove: (v: Partial<ViewState>) => void;
  onSelectUnit: (unit: AdminUnit | null) => void;
}

const ADMIN_SOURCE = "admin";
const ADMIN_FILL = "admin-fill";
const ADMIN_LINE = "admin-line";
const ADMIN_SELECTED = "admin-selected";

/** Line weight by level: provinces read as structure, chiefdoms as texture. */
const LINE_WIDTH: Record<AdminLevelId, number> = { adm1: 1.6, adm2: 1.1, adm3: 0.6 };

export default function MapView({ view, onMove, onSelectUnit }: Props) {
  const manifest = useManifest();
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false);

  // Everything the once-only init effect below needs, held in refs.
  //
  // The manifest can arrive after mount (it is fetched from /api/manifest) and
  // `onMove` is redefined whenever Explorer re-renders, but the map must be
  // built exactly once — rebuilding it would throw away the user's position and
  // reload every tile. Refs let the effect read the current value without
  // listing either as a dependency, which is a real fix rather than a
  // suppressed warning: the `moveend` handler now calls today's onMove instead
  // of the one that existed at mount. ROADMAP 0.8.
  const manifestRef = useRef(manifest);
  manifestRef.current = manifest;
  const onMoveRef = useRef(onMove);
  onMoveRef.current = onMove;
  const onSelectUnitRef = useRef(onSelectUnit);
  onSelectUnitRef.current = onSelectUnit;
  /** The feature currently under the cursor, so its highlight can be cleared
   *  when the cursor moves on. MapLibre has no "clear all feature state". */
  const hovered = useRef<string | number | undefined>(undefined);
  // The view at mount — a deep link or a shared URL. Later changes are handled
  // by the flyTo effect, not by rebuilding the map.
  const initialView = useRef(view);

  // --- init ---------------------------------------------------------------
  useEffect(() => {
    if (map.current || !container.current) return;
    const m0 = manifestRef.current;
    const bounds = m0.basemap.bounds;

    if (usingDemoBasemap(m0)) {
      // ROADMAP 2.3: the fallback is a whole-planet demo bucket with no
      // availability guarantee. Acceptable for local development, never in
      // production. Say so where a developer will actually see it.
      console.warn(
        "[slmap] No Sierra Leone basemap published — falling back to the " +
          "Protomaps public demo bucket. Set NEXT_PUBLIC_BASEMAP_URL or publish " +
          "one (ROADMAP 2.1). Do not ship this.",
      );
    }

    // PMTiles: one file on object storage, read with HTTP range requests.
    // No tile server to run, patch, or pay for.
    const protocol = new Protocol();
    maplibregl.addProtocol("pmtiles", protocol.tile);

    const m = new maplibregl.Map({
      container: container.current,
      style: {
        version: 8,
        glyphs:
          "https://protomaps.github.io/basemaps-assets/fonts/{fontstack}/{range}.pbf",
        sprite:
          "https://protomaps.github.io/basemaps-assets/sprites/v4/light",
        sources: {
          protomaps: {
            type: "vector",
            url: `pmtiles://${basemapUrl(m0)}`,
            attribution: m0.basemap.attribution,
          },
        },
        layers: pmLayers("protomaps", namedFlavor("light"), { lang: "en" }),
      },
      center: [initialView.current.lng, initialView.current.lat],
      zoom: initialView.current.zoom,
      // Sierra Leone only. Don't let people wander into an empty world.
      maxBounds: [
        [bounds[0] - 1.5, bounds[1] - 1.5],
        [bounds[2] + 1.5, bounds[3] + 1.5],
      ],
      minZoom: 6,
      maxZoom: 17,
      attributionControl: false,
    });

    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    m.addControl(
      new maplibregl.ScaleControl({ maxWidth: 100, unit: "metric" }),
      "bottom-left",
    );
    m.addControl(
      new maplibregl.AttributionControl({ compact: true }),
      "bottom-right",
    );

    m.on("load", () => setReady(true));
    m.on("moveend", () => {
      const c = m.getCenter();
      onMoveRef.current({ lng: c.lng, lat: c.lat, zoom: m.getZoom() });
    });

    map.current = m;
    return () => {
      m.remove();
      map.current = null;
      maplibregl.removeProtocol("pmtiles");
    };
  }, []);

  // --- fly to view changes coming from outside (search, deep link) ---------
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const c = m.getCenter();
    const moved =
      Math.abs(c.lng - view.lng) > 1e-4 ||
      Math.abs(c.lat - view.lat) > 1e-4 ||
      Math.abs(m.getZoom() - view.zoom) > 0.05;
    if (moved) {
      // ROADMAP 2.6. A 900ms camera flight is exactly the kind of motion
      // `prefers-reduced-motion` exists to stop, and honouring it in CSS alone
      // would not touch it. Reading the query at the moment of the move rather
      // than at mount means a reader who changes the setting is respected
      // without a reload.
      const still =
        typeof window !== "undefined" &&
        window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      m.flyTo({
        center: [view.lng, view.lat],
        zoom: view.zoom,
        duration: still ? 0 : 900,
      });
    }
  }, [view.lng, view.lat, view.zoom, ready]);

  // --- administrative boundaries ------------------------------------------
  // MapView never added this source at all before ROADMAP 2.4: it drew a
  // basemap and one data layer, and the boundaries — the join key for every
  // number this project will ever publish — were invisible.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;

    for (const id of [ADMIN_SELECTED, ADMIN_LINE, ADMIN_FILL]) {
      if (m.getLayer(id)) m.removeLayer(id);
    }
    if (m.getSource(ADMIN_SOURCE)) m.removeSource(ADMIN_SOURCE);
    hovered.current = undefined;

    const level = view.admin;
    if (!level) return;

    const published = cdnUrl(manifest, manifest.admin.url);
    const isPublished = Boolean(published && !published.startsWith("https://data.example.org"));

    if (isPublished) {
      // The real path: one PMTiles file on object storage, read with range
      // requests. `promoteId` makes the p-code the feature id, so feature
      // state is keyed on the same thing every statistic is keyed on.
      m.addSource(ADMIN_SOURCE, {
        type: "vector",
        url: `pmtiles://${published}`,
        promoteId: "pcode",
        attribution: manifest.admin.source,
      });
    } else {
      // The fallback: the GeoJSON committed to the repo, behind a route so it
      // is not bundled into everyone's JavaScript. ROADMAP 1.4 replaces this.
      m.addSource(ADMIN_SOURCE, {
        type: "geojson",
        data: withBase(`/api/boundaries/${level}.json`),
        // The committed COD-AB files carry a unique pcode on every feature
        // (fetch_admin.py refuses a file that does not), so key feature state
        // on it, as the PMTiles path does. The selected unit is held in the
        // URL as a p-code; with generated ids its highlight matched nothing.
        promoteId: "pcode",
        attribution: manifest.admin.source,
      });
    }

    const sourceLayer = isPublished
      ? { "source-layer": manifest.admin.levels.find((l) => l.id === level)?.sourceLayer ?? level }
      : {};

    // An invisible fill is what makes a polygon clickable and hoverable. Its
    // opacity rises only under the cursor.
    m.addLayer({
      id: ADMIN_FILL,
      type: "fill",
      source: ADMIN_SOURCE,
      ...sourceLayer,
      paint: {
        "fill-color": "#0369a1",
        "fill-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.18, 0],
      },
    });

    m.addLayer({
      id: ADMIN_LINE,
      type: "line",
      source: ADMIN_SOURCE,
      ...sourceLayer,
      paint: {
        "line-color": "#1f2937",
        "line-width": LINE_WIDTH[level],
        "line-opacity": 0.55,
      },
    });

    m.addLayer({
      id: ADMIN_SELECTED,
      type: "line",
      source: ADMIN_SOURCE,
      ...sourceLayer,
      paint: {
        "line-color": "#0369a1",
        "line-width": LINE_WIDTH[level] + 1.8,
        "line-opacity": ["case", ["boolean", ["feature-state", "selected"], false], 1, 0],
      },
    });
  }, [view.admin, ready, manifest]);

  // --- hover and click on a boundary --------------------------------------
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;

    const setHover = (id: string | number | undefined, on: boolean) => {
      if (id === undefined || !m.getSource(ADMIN_SOURCE)) return;
      m.setFeatureState({ source: ADMIN_SOURCE, id }, { hover: on });
    };

    const onMouseMove = (e: maplibregl.MapLayerMouseEvent) => {
      const f = e.features?.[0];
      if (!f || f.id === hovered.current) return;
      setHover(hovered.current, false);
      hovered.current = f.id;
      setHover(f.id, true);
      m.getCanvas().style.cursor = "pointer";
    };

    const onMouseLeave = () => {
      setHover(hovered.current, false);
      hovered.current = undefined;
      m.getCanvas().style.cursor = "";
    };

    const onClick = (e: maplibregl.MapLayerMouseEvent) => {
      const props = e.features?.[0]?.properties;
      if (!props) return;
      onSelectUnitRef.current({
        // fetch_admin.py normalises COD-AB to name/pcode. shapeName is a
        // leftover guard for boundary files that predate it.
        pcode: (props.pcode as string) ?? null,
        name: (props.name as string) ?? (props.shapeName as string) ?? "",
        level: (props.level as AdminLevelId) ?? view.admin ?? "adm2",
      });
    };

    m.on("mousemove", ADMIN_FILL, onMouseMove);
    m.on("mouseleave", ADMIN_FILL, onMouseLeave);
    m.on("click", ADMIN_FILL, onClick);
    return () => {
      m.off("mousemove", ADMIN_FILL, onMouseMove);
      m.off("mouseleave", ADMIN_FILL, onMouseLeave);
      m.off("click", ADMIN_FILL, onClick);
    };
  }, [ready, view.admin]);

  // --- paint the selected unit --------------------------------------------
  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !m.getSource(ADMIN_SOURCE)) return;
    m.removeFeatureState({ source: ADMIN_SOURCE });
    if (view.unit) {
      m.setFeatureState({ source: ADMIN_SOURCE, id: view.unit }, { selected: true });
    }
  }, [view.unit, view.admin, ready]);

  // --- swap the active data layer -----------------------------------------
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;

    for (const l of manifest.layers) {
      const id = `data-${l.id}`;
      if (m.getLayer(id)) m.removeLayer(id);
      if (m.getSource(id)) m.removeSource(id);
    }

    if (!view.layer) return;
    const layer = getLayer(manifest, view.layer);
    // A pending layer has no URL yet — the panel greys it out and says so.
    if (!layer || layer.status !== "ready" || !layer.url) return;

    const id = `data-${layer.id}`;
    const url = cdnUrl(manifest, layer.url)!;

    if (layer.kind === "raster") {
      m.addSource(id, {
        type: "raster",
        url: `pmtiles://${url}`,
        tileSize: 256,
        attribution: layer.citation ?? undefined,
      });
      m.addLayer({
        id,
        type: "raster",
        source: id,
        paint: { "raster-opacity": 0.75 },
      });
    } else {
      m.addSource(id, { type: "vector", url: `pmtiles://${url}` });
      m.addLayer({
        id,
        type: "fill",
        source: id,
        "source-layer": layer.sourceLayer ?? layer.id,
        paint: {
          "fill-color": ["interpolate", ["linear"], ["get", "value"], 0, "#dbeafe", 1, "#1d4ed8"],
          "fill-opacity": 0.7,
        },
      });
    }
  }, [view.layer, ready, manifest]);

  return (
    <div
      ref={container}
      className="map"
      role="application"
      aria-label={
        view.admin
          ? `Map of Sierra Leone showing ${view.admin} boundaries` +
            (levelBlocked(manifest, view.admin) ? " (wrong vintage — for orientation only)" : "")
          : "Map of Sierra Leone"
      }
    />
  );
}
