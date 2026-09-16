"use client";

import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";
import { layers as pmLayers, namedFlavor } from "@protomaps/basemaps";
import "maplibre-gl/dist/maplibre-gl.css";

import { basemapUrl, cdnUrl, getLayer, usingDemoBasemap } from "@/lib/manifest";
import { useManifest } from "@/lib/manifest-context";
import type { ViewState } from "@/lib/url-state";

interface Props {
  view: ViewState;
  onMove: (v: Partial<ViewState>) => void;
}

export default function MapView({ view, onMove }: Props) {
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
      m.flyTo({ center: [view.lng, view.lat], zoom: view.zoom, duration: 900 });
    }
  }, [view.lng, view.lat, view.zoom, ready]);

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

  return <div ref={container} className="map" aria-label="Map of Sierra Leone" />;
}
