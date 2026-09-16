/**
 * Every view is addressable:
 *   /?place=kroo-bay&layer=flood-frequency&z=14&lang=kri
 *
 * This is the distribution mechanism, not a nicety. A reporter shares a link to
 * the exact place they're writing about and /api/og renders the map card for
 * the unfurl. Shares are also the impact evidence a funder will ask for, so
 * instrument them from the first commit.
 */
import type { Lang } from "./i18n";

/** The three levels of Sierra Leone's administrative structure, or none. */
export type AdminLevelId = "adm1" | "adm2" | "adm3";
export const ADMIN_LEVELS: AdminLevelId[] = ["adm1", "adm2", "adm3"];
const isAdminLevel = (v: string | null): v is AdminLevelId =>
  v !== null && (ADMIN_LEVELS as string[]).includes(v);

export interface ViewState {
  lng: number;
  lat: number;
  zoom: number;
  layer: string | null;
  place: string | null;
  /** Which boundary level is drawn, or null for none. */
  admin: AdminLevelId | null;
  /** p-code of the selected unit, or null. Shareable: a link to a district is
   *  a link to the thing a reporter is writing about. */
  unit: string | null;
  lang: Lang;
}

export const DEFAULT_VIEW: ViewState = {
  lng: -11.8,
  lat: 8.45,
  zoom: 7.2,
  layer: null,
  place: null,
  // District is the level Sierra Leonean reporting is done at, and it is the
  // middle of the three by weight. Chiefdom is roughly three times the bytes,
  // which matters on the connection this is built for — so it is opt-in.
  admin: "adm2",
  unit: null,
  lang: "en",
};

export function parseView(sp: URLSearchParams): ViewState {
  const num = (k: string, d: number) => {
    const raw = sp.get(k);
    // `Number("")` is 0, and 0 is finite — so `?lng=` used to put the reader at
    // 0°N 0°E, in the Gulf of Guinea, several hundred kilometres outside the
    // map's own bounds. An empty or blank value is a missing value.
    if (raw === null || raw.trim() === "") return d;
    const v = Number(raw);
    return Number.isFinite(v) ? v : d;
  };
  const lang = sp.get("lang");
  const admin = sp.get("adm");
  return {
    lng: num("lng", DEFAULT_VIEW.lng),
    lat: num("lat", DEFAULT_VIEW.lat),
    zoom: num("z", DEFAULT_VIEW.zoom),
    layer: sp.get("layer"),
    place: sp.get("place"),
    // "none" is how a share says "I turned the boundaries off" — distinct from
    // the parameter being absent, which means "use the default".
    admin: admin === null ? DEFAULT_VIEW.admin : isAdminLevel(admin) ? admin : null,
    unit: sp.get("unit"),
    lang: lang === "kri" ? "kri" : "en",
  };
}

export function serialiseView(v: ViewState): string {
  const sp = new URLSearchParams();
  sp.set("lng", v.lng.toFixed(4));
  sp.set("lat", v.lat.toFixed(4));
  sp.set("z", v.zoom.toFixed(1));
  if (v.layer) sp.set("layer", v.layer);
  if (v.place) sp.set("place", v.place);
  if (v.admin !== DEFAULT_VIEW.admin) sp.set("adm", v.admin ?? "none");
  if (v.unit) sp.set("unit", v.unit);
  if (v.lang !== "en") sp.set("lang", v.lang);
  return sp.toString();
}

export function shareUrl(v: ViewState, origin?: string): string {
  const base = origin ?? process.env.NEXT_PUBLIC_SITE_URL ?? "";
  return `${base}/?${serialiseView(v)}`;
}
