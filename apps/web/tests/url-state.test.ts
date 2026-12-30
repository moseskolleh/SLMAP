/**
 * Every view is addressable, and a shared link is the distribution mechanism —
 * see the comment at the top of lib/url-state.ts. A round-trip that loses the
 * place or the language silently sends a reader somewhere else. ROADMAP 0.9.
 */
import { describe, expect, it } from "vitest";
import { bundledManifest } from "@/lib/manifest";
import {
  ALL_FLOODS,
  DEFAULT_VIEW,
  mapLink,
  parsePosition,
  parseView,
  serialiseView,
  ZOOM_RANGE,
  type ViewState,
} from "@/lib/url-state";

const parse = (qs: string) => parseView(new URLSearchParams(qs));
const position = (qs: string) => parsePosition(new URLSearchParams(qs));

describe("parseView", () => {
  it("returns the default view for an empty query string", () => {
    expect(parse("")).toEqual(DEFAULT_VIEW);
  });

  it("reads every parameter", () => {
    expect(
      parse("lng=-13.239&lat=8.487&z=15&layer=flood-frequency&floods=makeni&place=kroo-bay&adm=adm3&unit=SL0101&bg=hybrid&lang=kri"),
    ).toEqual({
      lng: -13.239,
      lat: 8.487,
      zoom: 15,
      layer: "flood-frequency",
      floods: "makeni",
      place: "kroo-bay",
      admin: "adm3",
      unit: "SL0101",
      background: "hybrid",
      lang: "kri",
    });
  });

  it("takes a background it does not know for the map", () => {
    for (const bg of ["", "terrain", "SATELLITE", "map"]) {
      expect(parse(`bg=${bg}`).background, bg).toBe("map");
    }
  });

  it("ignores a position when either half of it makes no sense", () => {
    // It used to take each half by itself, and put "lng=north&lat=8.487" at a
    // point nobody had chosen.
    for (const qs of ["lng=north&lat=8.487", "lng=-13.2", "lat=8.487", "lng=&lat=8.487"]) {
      expect(parse(qs), qs).toEqual(DEFAULT_VIEW);
      expect(position(qs), qs).toBeNull();
    }
  });

  it("ignores a position that is not on the map", () => {
    // `?lat=100` used to reach MapLibre, which threw, and the page went blank.
    // The one with the halves swapped is the mistake people make.
    for (const qs of ["lng=-12&lat=100", "lng=8.48&lat=-13.23", "lng=0&lat=0", "lng=1e9&lat=8"]) {
      expect(position(qs), qs).toBeNull();
      expect(parse(qs), qs).toEqual(DEFAULT_VIEW);
    }
  });

  it("falls back for empty, infinite and NaN zooms, and keeps the position", () => {
    for (const z of ["", "Infinity", "NaN", "close"]) {
      expect(position(`lng=-13.2&lat=8.5&z=${z}`)).toEqual({
        lng: -13.2,
        lat: 8.5,
        zoom: DEFAULT_VIEW.zoom,
      });
    }
  });

  it("keeps the zoom within what the map can show", () => {
    expect(position("lng=-13.2&lat=8.5&z=99")!.zoom).toBe(ZOOM_RANGE.max);
    expect(position("lng=-13.2&lat=8.5&z=-4")!.zoom).toBe(ZOOM_RANGE.min);
  });

  it("treats any language that is not kri as English", () => {
    expect(parse("lang=kri").lang).toBe("kri");
    expect(parse("lang=en").lang).toBe("en");
    expect(parse("lang=fr").lang).toBe("en");
    expect(parse("lang=").lang).toBe("en");
  });

  it("does not choke on junk", () => {
    expect(() => parse("%%%&=&layer&&&z=z=z")).not.toThrow();
    // An empty value is no value.
    expect(parse("layer&place=&unit=")).toEqual(DEFAULT_VIEW);
  });
});

describe("round trip", () => {
  const views: ViewState[] = [
    DEFAULT_VIEW,
    { lng: -13.239, lat: 8.487, zoom: 15, layer: "flood-frequency", floods: "makeni", place: "kroo-bay", admin: "adm3", unit: "SL0101", background: "satellite", lang: "kri" },
    { lng: -11.188, lat: 7.877, zoom: 13.5, layer: null, floods: ALL_FLOODS, place: null, admin: null, unit: null, background: "hybrid", lang: "en" },
  ];

  it.each(views)("survives serialise -> parse ($place)", (v) => {
    const back = parse(serialiseView(v));
    // Coordinates are written at fixed precision on purpose: a shareable URL
    // should not carry sixteen decimal places of float noise.
    expect(back.lng).toBeCloseTo(v.lng, 4);
    expect(back.lat).toBeCloseTo(v.lat, 4);
    expect(back.zoom).toBeCloseTo(v.zoom, 1);
    expect(back.layer).toBe(v.layer);
    expect(back.floods).toBe(v.floods);
    expect(back.place).toBe(v.place);
    expect(back.admin).toBe(v.admin);
    expect(back.unit).toBe(v.unit);
    expect(back.background).toBe(v.background);
    expect(back.lang).toBe(v.lang);
  });

  it("omits null layer and place rather than writing the string 'null'", () => {
    const qs = serialiseView(DEFAULT_VIEW);
    expect(qs).not.toContain("layer=");
    expect(qs).not.toContain("floods=");
    expect(qs).not.toContain("place=");
    expect(qs).not.toContain("null");
  });

  it("omits lang when it is English, so the common URL stays short", () => {
    expect(serialiseView(DEFAULT_VIEW)).not.toContain("lang=");
    expect(serialiseView({ ...DEFAULT_VIEW, lang: "kri" })).toContain("lang=kri");
  });
});

describe("the admin level parameter", () => {
  it("defaults to district when the parameter is absent", () => {
    expect(parse("").admin).toBe("adm2");
  });

  it("round-trips an explicit 'off'", () => {
    // Absent means "use the default"; "none" means "I turned them off". A
    // share has to be able to say the second thing.
    const qs = serialiseView({ ...DEFAULT_VIEW, admin: null });
    expect(qs).toContain("adm=none");
    expect(parse(qs).admin).toBeNull();
  });

  it("omits the parameter when the level is the default", () => {
    expect(serialiseView(DEFAULT_VIEW)).not.toContain("adm=");
  });

  it("treats an unknown level as off rather than guessing", () => {
    expect(parse("adm=adm9").admin).toBeNull();
    expect(parse("adm=district").admin).toBeNull();
  });

  it.each(["adm1", "adm2", "adm3"])("accepts %s", (level) => {
    expect(parse(`adm=${level}`).admin).toBe(level);
  });
});

describe("a link that leaves the position out", () => {
  it("is what a place or a district is shared as, until the map is moved", () => {
    const v = { ...DEFAULT_VIEW, unit: "SL0206" };
    expect(serialiseView(v, { position: false })).toBe("unit=SL0206");
    expect(parse("unit=SL0206")).toEqual(v);
    expect(position("unit=SL0206")).toBeNull();
  });

  it("is empty for the view the site opens on", () => {
    expect(serialiseView(DEFAULT_VIEW, { position: false })).toBe("");
  });
});

describe("mapLink", () => {
  it("links to the map, with only what it was given", () => {
    expect(mapLink({})).toBe("/");
    expect(mapLink({ unit: "SL0206" })).toBe("/?unit=SL0206");
    expect(mapLink({ place: "kroo-bay" })).toBe("/?place=kroo-bay");
  });

  it("keeps a position when there is one", () => {
    const link = mapLink({ lng: -13.24, lat: 8.49, zoom: 15 });
    expect(position(link.slice(2))).toEqual({ lng: -13.24, lat: 8.49, zoom: 15 });
  });
});

describe("the map's zoom range", () => {
  it("starts where the map view draws from", async () => {
    const { readFileSync } = await import("node:fs");
    const source = readFileSync(new URL("../src/components/MapView.tsx", import.meta.url), "utf8");
    expect(source).toContain(`minZoom: ${ZOOM_RANGE.min},`);
  });

  it("does not clamp the default view", () => {
    expect(DEFAULT_VIEW.zoom).toBeGreaterThan(ZOOM_RANGE.min);
    const [w, s, e, n] = bundledManifest.basemap.bounds;
    expect(DEFAULT_VIEW.lng > w && DEFAULT_VIEW.lng < e).toBe(true);
    expect(DEFAULT_VIEW.lat > s && DEFAULT_VIEW.lat < n).toBe(true);
  });
});
