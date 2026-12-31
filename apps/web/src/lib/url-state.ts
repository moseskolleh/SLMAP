/**
 * Every view is addressable:
 *   /?place=kroo-bay&layer=vegetation-anomaly&lang=kri
 *   /?lng=-13.2417&lat=8.4878&z=15&unit=SL0402&bg=satellite
 *   /?floods=makeni&layer=water-in-rains
 *
 * This is the distribution mechanism, not a nicety. A reporter shares a link to
 * the exact place they're writing about. Shares are also the impact evidence a
 * funder will ask for, so instrument them from the first commit.
 *
 * A link may be typed by hand, cut short by a messaging app or written years
 * ago. Anything in it that makes no sense is dropped, and the rest is used.
 */
import type { Lang } from "./i18n";
import { inBounds, type Bounds } from "./geo";
import { bundledManifest } from "./manifest";

/** The three levels of Sierra Leone's administrative structure, or none. */
export type AdminLevelId = "adm1" | "adm2" | "adm3";
export const ADMIN_LEVELS: AdminLevelId[] = ["adm1", "adm2", "adm3"];
const isAdminLevel = (v: string | null): v is AdminLevelId =>
  v !== null && (ADMIN_LEVELS as string[]).includes(v);

/** What lies under everything: the drawn map, pictures taken by satellite, or
 *  those with the roads and the names on them. */
export type Background = "map" | "satellite" | "hybrid";
export const BACKGROUNDS: Background[] = ["map", "satellite", "hybrid"];
const isBackground = (v: string | null): v is Background =>
  v !== null && (BACKGROUNDS as string[]).includes(v);

export interface ViewState {
  lng: number;
  lat: number;
  zoom: number;
  layer: string | null;
  /** The places whose floods were reported: the id of the one that is open,
   *  ALL_FLOODS with none open, or null when they are not shown. They lie over
   *  whatever layer is on. */
  floods: string | null;
  place: string | null;
  /** Which boundary level is drawn, or null for none. */
  admin: AdminLevelId | null;
  /** p-code of the selected unit, or null. Shareable: a link to a district is
   *  a link to the thing a reporter is writing about. */
  unit: string | null;
  background: Background;
  lang: Lang;
}

/** All the reported floods, and none of them open. */
export const ALL_FLOODS = "all";

export const DEFAULT_VIEW: ViewState = {
  lng: -11.8,
  lat: 8.45,
  zoom: 7.2,
  layer: null,
  floods: null,
  place: null,
  // District is the level Sierra Leonean reporting is done at, and it is the
  // middle of the three by weight. Chiefdom is roughly twice the bytes,
  // which matters on the connection this is built for — so it is opt-in.
  admin: "adm2",
  unit: null,
  // The one that is drawn here, works offline, and weighs the least.
  background: "map",
  lang: "en",
};

/** The country, as the map frames it when a link says nothing else. */
export const COUNTRY: Bounds = bundledManifest.basemap.bounds;

/** How far past the border the map can be dragged, in degrees. Further over the sea:
 *  that is where the legend is, and in a small frame the country is beside it. */
const MARGIN = 1.5;
const SEA_MARGIN = 3;
export const PAN_BOUNDS: Bounds = [
  COUNTRY[0] - SEA_MARGIN,
  COUNTRY[1] - MARGIN,
  COUNTRY[2] + MARGIN,
  COUNTRY[3] + MARGIN,
];

/** The map's zoom range. MapView repeats the lower one, where
 *  pipeline/tests/test_config_contract.py checks it against the tiles. */
export const ZOOM_RANGE = { min: 6, max: 17 } as const;

/** A finite number from the query string, or null. `Number("")` is 0, which
 *  once put readers of `?lng=` in the Gulf of Guinea. */
function numberIn(sp: URLSearchParams, key: string): number | null {
  const raw = sp.get(key);
  if (raw === null || raw.trim() === "") return null;
  const v = Number(raw);
  return Number.isFinite(v) ? v : null;
}

const clampZoom = (z: number) => Math.min(ZOOM_RANGE.max, Math.max(ZOOM_RANGE.min, z));

/**
 * The position a link names, or null when it does not name one on this map.
 *
 * Both coordinates, or neither: half a position is not a place. One outside
 * the map is ignored rather than pulled to the nearest edge, which would open
 * on a stretch of sea. `?lat=100` used to be passed on as it was, and took the
 * whole page down.
 */
export function parsePosition(
  sp: URLSearchParams,
): Pick<ViewState, "lng" | "lat" | "zoom"> | null {
  const [lng, lat, z] = [numberIn(sp, "lng"), numberIn(sp, "lat"), numberIn(sp, "z")];
  if (lng === null || lat === null || !inBounds([lng, lat], PAN_BOUNDS)) return null;
  return { lng, lat, zoom: clampZoom(z ?? DEFAULT_VIEW.zoom) };
}

export function parseView(sp: URLSearchParams): ViewState {
  const lang = sp.get("lang");
  const admin = sp.get("adm");
  const background = sp.get("bg");
  const { lng, lat, zoom } = parsePosition(sp) ?? DEFAULT_VIEW;
  return {
    lng,
    lat,
    zoom,
    layer: sp.get("layer") || null,
    floods: sp.get("floods") || null,
    place: sp.get("place") || null,
    // "none" is how a share says "I turned the boundaries off" — distinct from
    // the parameter being absent, which means "use the default".
    admin: admin === null ? DEFAULT_VIEW.admin : isAdminLevel(admin) ? admin : null,
    unit: sp.get("unit") || null,
    background: isBackground(background) ? background : DEFAULT_VIEW.background,
    lang: lang === "kri" ? "kri" : "en",
  };
}

/**
 * The query string for a view. Leave the position out when the reader has not
 * chosen one: `?unit=SL0206` then opens on Falaba framed for whatever screen
 * it is opened on, not at a zoom that suited the sender's.
 */
export function serialiseView(v: ViewState, { position = true } = {}): string {
  const sp = new URLSearchParams();
  if (position) {
    sp.set("lng", v.lng.toFixed(4));
    sp.set("lat", v.lat.toFixed(4));
    sp.set("z", v.zoom.toFixed(1));
  }
  if (v.layer) sp.set("layer", v.layer);
  if (v.floods) sp.set("floods", v.floods);
  if (v.place) sp.set("place", v.place);
  if (v.admin !== DEFAULT_VIEW.admin) sp.set("adm", v.admin ?? "none");
  if (v.unit) sp.set("unit", v.unit);
  if (v.background !== DEFAULT_VIEW.background) sp.set("bg", v.background);
  if (v.lang !== "en") sp.set("lang", v.lang);
  return sp.toString();
}

/** The address of a view on the map. For the pages that link into it. */
export function mapLink(v: Partial<ViewState>): string {
  const query = serialiseView({ ...DEFAULT_VIEW, ...v }, { position: v.lng !== undefined });
  return query ? `/?${query}` : "/";
}
