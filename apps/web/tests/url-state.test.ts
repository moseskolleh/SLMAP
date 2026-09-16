/**
 * Every view is addressable, and a shared link is the distribution mechanism —
 * see the comment at the top of lib/url-state.ts. A round-trip that loses the
 * place or the language silently sends a reader somewhere else. ROADMAP 0.9.
 */
import { describe, expect, it } from "vitest";
import { DEFAULT_VIEW, parseView, serialiseView, shareUrl, type ViewState } from "@/lib/url-state";

const parse = (qs: string) => parseView(new URLSearchParams(qs));

describe("parseView", () => {
  it("returns the default view for an empty query string", () => {
    expect(parse("")).toEqual(DEFAULT_VIEW);
  });

  it("reads every parameter", () => {
    expect(
      parse("lng=-13.239&lat=8.487&z=15&layer=flood-frequency&place=kroo-bay&adm=adm3&unit=SL0101&lang=kri"),
    ).toEqual({
      lng: -13.239,
      lat: 8.487,
      zoom: 15,
      layer: "flood-frequency",
      place: "kroo-bay",
      admin: "adm3",
      unit: "SL0101",
      lang: "kri",
    });
  });

  it("falls back to the default for a non-numeric coordinate", () => {
    const v = parse("lng=north&lat=8.487");
    expect(v.lng).toBe(DEFAULT_VIEW.lng);
    expect(v.lat).toBe(8.487);
  });

  it("falls back for empty, infinite and NaN values", () => {
    expect(parse("lng=").lng).toBe(DEFAULT_VIEW.lng);
    expect(parse("z=Infinity").zoom).toBe(DEFAULT_VIEW.zoom);
    expect(parse("z=NaN").zoom).toBe(DEFAULT_VIEW.zoom);
  });

  it("treats any language that is not kri as English", () => {
    expect(parse("lang=kri").lang).toBe("kri");
    expect(parse("lang=en").lang).toBe("en");
    expect(parse("lang=fr").lang).toBe("en");
    expect(parse("lang=").lang).toBe("en");
  });

  it("does not choke on junk", () => {
    expect(() => parse("%%%&=&layer&&&z=z=z")).not.toThrow();
    expect(parse("layer").layer).toBe("");
  });
});

describe("round trip", () => {
  const views: ViewState[] = [
    DEFAULT_VIEW,
    { lng: -13.239, lat: 8.487, zoom: 15, layer: "flood-frequency", place: "kroo-bay", admin: "adm3", unit: "SL0101", lang: "kri" },
    { lng: -11.188, lat: 7.877, zoom: 13.5, layer: null, place: null, admin: null, unit: null, lang: "en" },
  ];

  it.each(views)("survives serialise -> parse ($place)", (v) => {
    const back = parse(serialiseView(v));
    // Coordinates are written at fixed precision on purpose: a shareable URL
    // should not carry sixteen decimal places of float noise.
    expect(back.lng).toBeCloseTo(v.lng, 4);
    expect(back.lat).toBeCloseTo(v.lat, 4);
    expect(back.zoom).toBeCloseTo(v.zoom, 1);
    expect(back.layer).toBe(v.layer);
    expect(back.place).toBe(v.place);
    expect(back.admin).toBe(v.admin);
    expect(back.unit).toBe(v.unit);
    expect(back.lang).toBe(v.lang);
  });

  it("omits null layer and place rather than writing the string 'null'", () => {
    const qs = serialiseView(DEFAULT_VIEW);
    expect(qs).not.toContain("layer=");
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

describe("shareUrl", () => {
  it("uses the origin it is given", () => {
    expect(shareUrl(DEFAULT_VIEW, "https://example.org")).toMatch(/^https:\/\/example\.org\/\?/);
  });

  it("produces a parseable query string", () => {
    const url = new URL(shareUrl({ ...DEFAULT_VIEW, place: "bo" }, "https://example.org"));
    expect(parseView(url.searchParams).place).toBe("bo");
  });
});
