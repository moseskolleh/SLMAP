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

export interface ViewState {
  lng: number;
  lat: number;
  zoom: number;
  layer: string | null;
  place: string | null;
  lang: Lang;
}

export const DEFAULT_VIEW: ViewState = {
  lng: -11.8,
  lat: 8.45,
  zoom: 7.2,
  layer: null,
  place: null,
  lang: "en",
};

export function parseView(sp: URLSearchParams): ViewState {
  const num = (k: string, d: number) => {
    const v = Number(sp.get(k));
    return Number.isFinite(v) && sp.has(k) ? v : d;
  };
  const lang = sp.get("lang");
  return {
    lng: num("lng", DEFAULT_VIEW.lng),
    lat: num("lat", DEFAULT_VIEW.lat),
    zoom: num("z", DEFAULT_VIEW.zoom),
    layer: sp.get("layer"),
    place: sp.get("place"),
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
  if (v.lang !== "en") sp.set("lang", v.lang);
  return sp.toString();
}

export function shareUrl(v: ViewState, origin?: string): string {
  const base = origin ?? process.env.NEXT_PUBLIC_SITE_URL ?? "";
  return `${base}/?${serialiseView(v)}`;
}
