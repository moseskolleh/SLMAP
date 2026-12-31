/**
 * The background map's style. ROADMAP 2.1, 9.3.
 *
 * It is there to be drawn on. What the layers over it show is mostly water,
 * in blue, and that has to be the strongest thing on the screen. So the land
 * is pale, the sea is grey, and nothing has a colour for its own sake. What
 * is named is what people find their way by: towns, rivers, roads, schools and
 * hospitals, and not every shop and bar that OpenStreetMap knows of.
 *
 * It needs nothing but the tiles. The Protomaps style normally fetches its
 * fonts and icons from protomaps.github.io, a second host that the map cannot
 * do without: when it is slow or blocked, every label is missing. Here the
 * style names no font server, so MapLibre draws the letters with the fonts
 * already on the device, and the few icons that matter are drawn below.
 *
 * The satellite pictures are the exception, and why they are not what a reader
 * starts with: they come from another host, lib/imagery.ts, and only once a
 * reader has asked for them.
 */
import type maplibregl from "maplibre-gl";
import { layers as protomapsLayers, namedFlavor, type Flavor } from "@protomaps/basemaps";

import { IMAGERY_CREDIT, IMAGERY_MAXZOOM, IMAGERY_TILES } from "./imagery";
import { basemapUrl, type Manifest } from "./manifest";
import type { Background } from "./url-state";

export const BASEMAP = "protomaps";
export const IMAGERY = "imagery";
/** The names of the main towns, which come before any other name. */
export const MAIN_TOWNS = "main-towns";
/** The border as OpenStreetMap has it. */
export const COUNTRY_BORDER = "boundaries_country";

const OSM = "© OpenStreetMap contributors";
/** The credit OpenStreetMap asks for, with the link to its licence. In a tab
 *  of its own: in a frame it would open in place of the map. */
export const OSM_CREDIT =
  `<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">${OSM}</a>`;

/** Colours for what we draw, on a light and on a dark background, and on the
 *  satellite pictures. */
export const INK = {
  light: {
    line: "#1f2937",
    accent: "#0369a1",
    /** The names of districts and the rest. */
    area: "#075985",
    text: "#1f2937",
    /** The names of all that is smaller than a town. */
    quiet: "#545e6b",
    /** The names of rivers and bays. */
    river: "#2a5266",
    /** The marks of the reported floods, with `halo` around them. A colour that no
     *  layer has, and not the red or amber of a warning. --mark in globals.css. */
    report: "#701a75",
    halo: "#ffffff",
    land: "#f6f5f1",
    water: "#b9ccd6",
    /** Everywhere there is nothing to show. --ground in globals.css. */
    ground: "#d9dfe5",
  },
  dark: {
    line: "#cbd5e1",
    accent: "#38bdf8",
    area: "#7dd3fc",
    text: "#e2e8f0",
    quiet: "#a3afbd",
    river: "#8fb4c9",
    report: "#f0abfc",
    halo: "#0d1117",
    land: "#222b38",
    water: "#0b131b",
    ground: "#2a3038",
  },
  // From above, Sierra Leone is a dark green and Freetown a reddish brown, on
  // whatever device. No letter can count on what is under it, so all of them
  // are nearly white and the dark edge around them does the work.
  pictures: {
    line: "#f1f5f9",
    accent: "#38bdf8",
    area: "#bae6fd",
    text: "#ffffff",
    quiet: "#e2e8f0",
    river: "#cfe6f2",
    report: "#f0abfc",
    halo: "#0d1117",
    land: "#222b38",
    water: "#0b131b",
    ground: "#2a3038",
  },
} as const;
export type Ink = (typeof INK)[keyof typeof INK];

/** The rest of the ground. Only the background map has these. */
export const GROUND = {
  light: {
    homes: "#ece7dc",
    wetland: "#dde8e4",
    green: "#dde7d3",
    building: "#ddd6c8",
    buildingEdge: "#c3baa8",
    road: "#ffffff",
    roadEdge: "#d3ccbd",
    /** A main road seen from far off, where there is no room for its edges. */
    roadFar: "#b9ae99",
    path: "#cbc3b2",
    works: "#e6e4e1",
    care: "#f3dcd7",
    learning: "#f0e7cf",
    sand: "#f0e6c8",
    border: "#7d8794",
    /** The lines over the land where a layer cannot say: see lib/gaps.ts.
     *  --unknown in globals.css. */
    unknown: "#7d8794",
  },
  dark: {
    homes: "#2a3342",
    wetland: "#1e3038",
    green: "#203231",
    building: "#353f4f",
    buildingEdge: "#475467",
    road: "#4a576b",
    roadEdge: "#19202a",
    roadFar: "#4e5c71",
    path: "#3e495a",
    works: "#2d3541",
    care: "#40303a",
    learning: "#383430",
    sand: "#38362f",
    border: "#76839a",
    unknown: "#76839a",
  },
} as const;

type Theme = keyof typeof GROUND;

export const inkOn = (dark: boolean, background: Background): Ink =>
  INK[background !== "map" ? "pictures" : dark ? "dark" : "light"];

/** The colours, as the Protomaps layers ask for them. */
function flavor(theme: Theme): Flavor {
  const ink = INK[theme];
  const c = GROUND[theme];
  const base = namedFlavor(theme);
  const roads: Record<string, string> = {};
  for (const key of Object.keys(base)) {
    const [, kind, edge] =
      /^(?:tunnel_|bridges_)?(other|minor|link|major|highway)(?:_service|_a|_b)?(_casing.*)?$/.exec(key) ?? [];
    if (kind) roads[key] = edge ? c.roadEdge : kind === "other" ? c.path : c.road;
  }
  return {
    ...base,
    ...roads,
    // It would paint the country green from afar, and fade out by zoom 7.
    landcover: undefined,
    background: ink.ground,
    earth: ink.land,
    water: ink.water,
    pedestrian: c.works,
    pier: c.works,
    runway: c.roadEdge,
    buildings: c.building,
    railway: c.border,
    boundaries: c.border,
  };
}

/** What a stranger is sent to, and what someone who lives there steers by. */
const PUBLIC_PLACES = [
  ...["hospital", "clinic", "health_post", "school", "college", "university"],
  ...["townhall", "marketplace", "stadium", "cemetery", "landfill"],
  ...["aerodrome", "ferry_terminal", "bus_station"],
  ...["peak", "beach", "park", "nature_reserve", "national_park"],
];

type Layer = maplibregl.LayerSpecification;
type Symbols = maplibregl.SymbolLayerSpecification;
type Expression = maplibregl.ExpressionSpecification;

const oneOf = (...kinds: string[]): Expression => ["in", ["get", "kind"], ["literal", kinds]];

const byZoom = (...stops: (number | Expression)[]): Expression =>
  ["interpolate", ["linear"], ["zoom"], ...stops] as Expression;

/** The last of what the land is used for. After it come the water, the roads
 *  and the names. */
export const LAST_OF_LAND = "grounds";

/**
 * What the land is used for, from what lies under to what lies on top.
 *
 * Not woods, scrub or fields. OpenStreetMap has those where a volunteer once
 * traced them, which is around Koindu and hardly anywhere near Bo, and on a
 * map with a layer about vegetation the gaps would be taken for a finding.
 */
function landUse(theme: Theme): Layer[] {
  const c = GROUND[theme];
  const fill = (id: string, ...uses: [kinds: string[], color: string][]): Layer => ({
    id,
    type: "fill",
    source: BASEMAP,
    "source-layer": "landuse",
    filter: oneOf(...uses.flatMap(([kinds]) => kinds)),
    paint: { "fill-color": ["match", ["get", "kind"], ...uses.flat(), c.works] as never },
  });
  return [
    fill("reserves", [["national_park", "nature_reserve", "protected_area"], c.green]),
    fill("wetland", [["wetland"], c.wetland]),
    fill("homes", [["residential"], c.homes]),
    fill(
      LAST_OF_LAND,
      [["park", "cemetery", "golf_course", "pitch", "recreation_ground"], c.green],
      [["school", "college", "university", "kindergarten"], c.learning],
      [["hospital", "clinic"], c.care],
      [["beach", "sand"], c.sand],
      [["industrial", "commercial", "military", "aerodrome", "landfill", "quarry"], c.works],
    ),
  ];
}

/** The land, the water, the buildings and the roads. */
function ground(theme: Theme): Layer[] {
  const c = GROUND[theme];
  return (protomapsLayers(BASEMAP, flavor(theme)) as Layer[]).flatMap((l): Layer[] => {
    // The regions and counties of OpenStreetMap. Ours are the government's,
    // drawn over this map, and two sets of borders that disagree are worse
    // than one.
    if (l.id === "boundaries") return [];
    if (l.id === "earth") return [l, ...landUse(theme)];
    if (/^landuse_(park|urban_green|hospital|industrial|school|beach|zoo|aerodrome)$/.test(l.id)) return [];
    if (l.id === "buildings") {
      const paint = { "fill-color": c.building, "fill-outline-color": c.buildingEdge };
      return [{ ...l, paint } as Layer];
    }
    if (l.id === "roads_major" || l.id === "roads_highway") {
      const color = ["interpolate", ["linear"], ["zoom"], 9, c.roadFar, 11.5, c.road];
      return [{ ...l, paint: { ...l.paint, "line-color": color } } as Layer];
    }
    return [l];
  });
}

/**
 * The roads and the border, over the satellite pictures. Thin, and let through:
 * at 10 metres to the dot a road is often clearer in the picture than its line
 * would be, and what the line adds is that it is one.
 */
function roadsOnPictures(): Layer[] {
  return ground("dark").flatMap((l): Layer[] => {
    if (l.type !== "line") return [];
    if (l.id === COUNTRY_BORDER) {
      return [{ ...l, paint: { ...l.paint, "line-color": INK.pictures.line } }];
    }
    const kind = /^roads_(?:bridges_)?(other|minor|minor_service|link|major|highway)$/.exec(l.id)?.[1];
    if (!kind) return [];
    const main = kind === "major" || kind === "highway";
    return [
      {
        ...l,
        paint: {
          ...l.paint,
          "line-color": main ? "#ffe9b8" : "#ffffff",
          "line-width": main ? byZoom(7, 0.6, 13, 1.6, 17, 4) : byZoom(13, 0, 14, 0.7, 17, 2),
          "line-opacity": main ? 0.75 : 0.45,
        },
      } as Layer,
    ];
  });
}

/**
 * The names. MapLibre finds room for the last layer first, so these go from
 * what may be left out to what may not.
 */
function names(ink: Ink): Layer[] {
  const layer = (
    id: string,
    from: string,
    filter: Expression,
    layout: Symbols["layout"],
    { color = ink.quiet, halo = ink.halo, minzoom = 0 }: { color?: string; halo?: string; minzoom?: number } = {},
  ): Symbols => ({
    id,
    type: "symbol",
    source: BASEMAP,
    "source-layer": from,
    minzoom,
    filter,
    layout: {
      "text-field": ["coalesce", ["get", "name:en"], ["get", "name"]],
      "text-font": ["Sans Regular"],
      ...layout,
    },
    paint: { "text-color": color, "text-halo-color": halo, "text-halo-width": 1.3 },
  });

  const along = { "symbol-placement": "line", "text-size": byZoom(13, 11, 17, 13) } as const;
  const water = { color: ink.river, halo: ink.water };
  const italic = { "text-font": ["Sans Italic"], "text-letter-spacing": 0.06, "text-max-width": 8 };
  const isMain: Expression = [
    "any",
    ["has", "capital"],
    [">=", ["get", "population_rank"], 8],
  ];
  const isCapital: Expression = ["==", ["get", "capital"], "yes"];
  // Beside a dot when the whole country is in view, and on the town itself
  // once that is wider than its name.
  const town: Symbols["layout"] = {
    "icon-image": ["step", ["zoom"], ["case", isCapital, "capital", "townspot"], 8, ""],
    "text-variable-anchor": [
      "step",
      ["zoom"],
      ["literal", ["left", "right", "top", "bottom"]],
      8,
      ["literal", ["center"]],
    ],
    "text-radial-offset": 0.5,
    "text-justify": "auto",
    "text-max-width": 8,
    "text-padding": 5,
    "symbol-sort-key": ["get", "sort_key"],
  };

  return [
    layer("street-names", "roads", oneOf("minor_road", "path", "other"), along, { minzoom: 15 }),
    layer("road-names", "roads", oneOf("highway", "major_road"), along, { minzoom: 13 }),
    layer(
      "river-names",
      "water",
      oneOf("river", "stream", "canal"),
      { ...italic, ...along, "symbol-spacing": 400 },
      { ...water, minzoom: 10 },
    ),
    layer(
      "water-names",
      "water",
      oneOf("ocean", "sea", "bay", "strait", "lake", "water"),
      { ...italic, "text-size": byZoom(6, 11, 14, 13) },
      water,
    ),
    layer("islands", "earth", oneOf("island"), { ...italic, "text-size": 11 }),
    layer(
      "public-places",
      "pois",
      ["all", oneOf(...PUBLIC_PLACES), [">=", ["zoom"], ["get", "min_zoom"]]] as Expression,
      {
        "icon-image": "spot",
        "text-size": byZoom(13, 11, 17, 12.5),
        "text-variable-anchor": ["left", "right"],
        "text-radial-offset": 0.6,
        "text-justify": "auto",
        "text-max-width": 9,
        "symbol-sort-key": ["get", "min_zoom"],
      },
    ),
    layer("neighbourhoods", "places", oneOf("neighbourhood", "macrohood"), {
      "text-font": ["Sans Medium"],
      "text-size": byZoom(12, 11.5, 16, 15),
      "text-max-width": 7,
      "text-padding": byZoom(12, 14, 15, 4),
      "symbol-sort-key": ["get", "sort_key"],
    }),
    layer(
      "countries",
      "places",
      // Whose map this is goes without saying, and its name would lie across
      // five districts.
      ["all", oneOf("country"), ["!=", ["get", "name:en"], "Sierra Leone"]],
      {
        "text-size": byZoom(6, 13, 8, 16),
        "text-transform": "uppercase",
        "text-letter-spacing": 0.25,
      },
    ),
    layer(
      "towns",
      "places",
      ["all", oneOf("locality"), ["!", isMain]],
      { ...town, "text-size": byZoom(6, 11, 10, 12, 14, 14.5) },
      { color: ink.text },
    ),
    layer(
      MAIN_TOWNS,
      "places",
      ["all", oneOf("locality"), isMain],
      {
        ...town,
        "text-font": ["Sans Medium"],
        "text-size": byZoom(
          6, ["case", isCapital, 14, 12.5],
          9, ["case", isCapital, 17, 15],
          13, ["case", isCapital, 21, 18],
        ),
      },
      { color: ink.text },
    ),
  ];
}

export function basemapSource(m: Manifest): string | null {
  const url = basemapUrl(m);
  return url && `pmtiles://${url}`;
}

export function basemapStyle(
  m: Manifest,
  dark: boolean,
  background: Background = "map",
): maplibregl.StyleSpecification {
  const theme = dark ? "dark" : "light";
  const ink = inkOn(dark, background);
  // "Satellite" is the picture and nothing on it, so it does without the map.
  const url = background === "satellite" ? null : basemapSource(m);
  const pictures = background !== "map";
  const empty: Layer = {
    id: "background",
    type: "background",
    paint: { "background-color": ink.ground },
  };
  return {
    version: 8,
    sources: {
      ...(pictures && {
        [IMAGERY]: {
          type: "raster",
          tiles: [IMAGERY_TILES],
          tileSize: 256,
          maxzoom: IMAGERY_MAXZOOM,
          attribution: IMAGERY_CREDIT,
        },
      }),
      ...(url && {
        [BASEMAP]: {
          type: "vector",
          url,
          attribution: m.basemap.attribution.replace(OSM, OSM_CREDIT),
        },
      }),
    },
    layers: [
      ...(pictures ? [empty, { id: IMAGERY, type: "raster", source: IMAGERY } as Layer] : []),
      ...(url ? [...(pictures ? roadsOnPictures() : ground(theme)), ...names(ink)] : []),
      ...(pictures || url ? [] : [empty]),
    ],
  };
}

/** What the style asks for by name and we answer for: the dot beside a town,
 *  the ringed dot beside the capital, and the small one beside a school. */
const DOTS: Record<string, { radius: number; ring: boolean; solid: boolean }> = {
  townspot: { radius: 3, ring: true, solid: false },
  capital: { radius: 3.5, ring: true, solid: true },
  spot: { radius: 1.8, ring: false, solid: true },
};

/** And the marks of the reported floods. They are diamonds, because every other
 *  mark on the map is round: whole where the place itself is known, and with a
 *  hole where only its road or its town is. */
export const FLOOD = "flood";
export const FLOOD_NEAR = "flood-near";
/** From the middle to a corner: of the edge, of what is in it, and of the hole. */
const DIAMOND = { edge: 9.5, fill: 6.8, hole: 3.2 };

/**
 * Supplies an icon the style asked for and has no sheet to take it from. Any
 * other becomes an empty image: an unanswered request logs a warning per tile.
 */
export function addMissingIcon(map: maplibregl.Map, id: string, ink: Ink): void {
  if (map.hasImage(id)) return;
  const dot = DOTS[id];
  if (dot) {
    draw(map, id, 10, (g) => {
      const circle = (radius: number) => {
        g.beginPath();
        g.arc(0, 0, radius, 0, 2 * Math.PI);
      };
      if (dot.ring) {
        g.fillStyle = ink.halo;
        g.strokeStyle = ink.text;
        g.lineWidth = 1.5;
        circle(dot.radius);
        g.fill();
        g.stroke();
      }
      if (dot.solid) {
        g.fillStyle = dot.ring ? ink.text : ink.quiet;
        circle(1.8);
        g.fill();
      }
    });
  } else if (id === FLOOD || id === FLOOD_NEAR) {
    draw(map, id, 20, (g) => {
      const diamond = (r: number, colour: string) => {
        g.fillStyle = colour;
        g.beginPath();
        for (const [x, y] of [[0, -r], [r, 0], [0, r], [-r, 0]]) g.lineTo(x, y);
        g.fill();
      };
      diamond(DIAMOND.edge, ink.halo);
      diamond(DIAMOND.fill, ink.report);
      if (id === FLOOD_NEAR) diamond(DIAMOND.hole, ink.halo);
    });
  } else {
    map.addImage(id, { width: 1, height: 1, data: new Uint8Array(4) });
  }
}

/** An icon so many pixels wide, drawn around its middle. */
function draw(
  map: maplibregl.Map,
  id: string,
  width: number,
  on: (g: CanvasRenderingContext2D) => void,
): void {
  const ratio = 3; // as sharp as a phone's screen
  const size = width * ratio;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const g = canvas.getContext("2d");
  if (!g) return;
  g.scale(ratio, ratio);
  g.translate(width / 2, width / 2);
  on(g);
  map.addImage(id, g.getImageData(0, 0, size, size), { pixelRatio: ratio });
}
