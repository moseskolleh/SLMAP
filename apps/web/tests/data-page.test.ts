/**
 * What the data page says about the layers, on every day it will see: before
 * the first is published, with one that has no file here, and with one that
 * has. ROADMAP 7.4. In the repository none is ready, so without this the rest
 * would be seen working for the first time by the people it was written for.
 */
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Data from "@/app/data/page";
import { bundledManifest, type Layer } from "@/lib/manifest";

const FILE = {
  url: "layers/flood-frequency-2026-09.tif",
  format: "COG",
  bytes: 12_345_678,
  sha256: "ab".repeat(32),
  licence: "CC BY 4.0",
} as const;

vi.mock("@/lib/manifest", async (original) => {
  const real = await original<typeof import("@/lib/manifest")>();
  // A copy, for the tests to write in.
  return { ...real, bundledManifest: structuredClone(real.bundledManifest) };
});

const layer = (id: string): Layer => bundledManifest.layers.find((l) => l.id === id)!;

/** The page, and the part of it about the layers as a reader sees it. */
function read() {
  const html = renderToStaticMarkup(createElement(Data));
  const part = /The layers from satellites<\/h2>(.*?)<h2/s.exec(html)![1];
  const text = (s: string) => s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/ ([.,])/g, "$1");
  return { html, part, text: text(part) };
}

beforeEach(() => {
  // Whatever the manifest says that this is run with.
  for (const l of bundledManifest.layers) {
    Object.assign(l, { status: "pending", url: null, period: undefined, downloads: undefined });
  }
});

describe("the layers, before any is published", () => {
  it("are named, as what they are: not built", () => {
    const { part, text } = read();
    expect(text).toContain("None is published yet");
    expect(text).toContain(
      "Not built yet: Where water has been seen, Under water in the rains, Low ground, Vegetation health, Flood frequency and People in the flood zone.",
    );
    expect(part).toContain('href="/methods"');
    expect(part).not.toContain("<h3");
    expect(text).not.toContain("Cite as");
  });
});

describe("a layer that is on the map and has no file here", () => {
  beforeEach(() => {
    Object.assign(layer("vegetation-anomaly"), {
      status: "ready",
      url: "https://slmap.example/layers/vegetation-anomaly.pmtiles",
      period: "2026-11",
    });
  });

  it("is described, with its month, how to cite it and where its numbers are", () => {
    const { part, text } = read();
    const l = layer("vegetation-anomaly");
    expect(part.match(/<h3/g)).toHaveLength(1);
    expect(part).toContain("<h3>Vegetation health</h3>");
    expect(text).toContain("The map shows November 2026.");
    expect(text).toContain("There is no file of it here");
    expect(text).toContain("how it was made says where to get the numbers behind it.");
    expect(part).toContain('href="/methods/vegetation-anomaly"');
    expect(text).toContain(`Cite as: ${l.citation}`);
    // Nothing is offered that is not there: the picture is not a download.
    expect(part).not.toContain("SHA-256");
    expect(part).not.toContain(l.url!);
  });

  it("is no longer among those that are not built", () => {
    const { text } = read();
    expect(text).not.toContain("None is published yet");
    expect(text).toContain(
      "Not built yet: Where water has been seen, Under water in the rains, Low ground, Flood frequency and People in the flood zone.",
    );
  });

  it("does without a month when it is not of one, and gives a year as it is", () => {
    layer("vegetation-anomaly").period = undefined;
    expect(read().text).not.toContain("The map shows");
    layer("vegetation-anomaly").period = "2021";
    expect(read().text).toContain("The map shows 2021.");
  });
});

describe("a layer that may not be used commercially", () => {
  it("says so where it is described, and the others do not", () => {
    for (const id of ["terrain-susceptibility", "vegetation-anomaly"]) {
      Object.assign(layer(id), { status: "ready", period: "2010-2014" });
    }
    const { text } = read();
    expect(text).toContain("The map shows 2010–2014.");
    expect(text.match(/not for commercial use, and not in maps on other sites/g)).toHaveLength(1);
    const [low, green] = [text.indexOf("Low ground"), text.indexOf("Vegetation health")];
    const said = text.indexOf("not for commercial use, and not in maps");
    expect(low).toBeLessThan(said);
    expect(said).toBeLessThan(green);
  });
});

describe("a layer that has been published with its files", () => {
  it("is listed with them, their licence and checksum, and how to cite it", () => {
    Object.assign(layer("flood-frequency"), {
      status: "ready",
      citation: "Salone Watch (2026), flood frequency",
      downloads: [FILE],
    });
    const { part, text } = read();
    expect(part).toContain(`href="${bundledManifest.cdn}/${FILE.url}"`);
    expect(text).toContain("12.3 MB");
    expect(text).toContain(FILE.sha256);
    expect(text).toContain("Cite as: Salone Watch (2026), flood frequency");
    expect(part).toContain('href="/methods/flood-frequency"');
    expect(text).not.toContain("There is no file of it here");
    expect(text).not.toContain("None is published yet");
    // The others are still not there, and are not listed as if they were.
    expect(part.match(/SHA-256/g)).toHaveLength(1);
    expect(part.match(/<h3/g)).toHaveLength(1);
  });
});

describe("when every layer is ready", () => {
  it("nothing is said to be missing", () => {
    for (const l of bundledManifest.layers) l.status = "ready";
    const { part, text } = read();
    expect(part.match(/<h3/g)).toHaveLength(bundledManifest.layers.length);
    expect(text).not.toContain("Not built yet");
  });
});

describe("the first paragraph", () => {
  it("gives a business the files on the page, and not the whole map", () => {
    // Low ground is on the map, and is not for business.
    expect(read().html).toContain("Every file here is free to use, for business as well");
    expect(read().html).not.toContain("All of it is free");
  });
});

describe("the sources", () => {
  /** A table's rows by the name of the source. */
  const rows = (label: string) => {
    const table = new RegExp(`aria-label="${label}">(.*?)</table>`, "s").exec(read().html)![1];
    return new Map(
      [...table.matchAll(/<tr><th scope="row"><a [^>]*>(.*?)<\/a><\/th>(.*?)<\/tr>/gs)].map(
        ([, name, rest]) => [name, rest],
      ),
    );
  };
  const inUse = rows("Sources in use");
  const planned = rows("Sources for the layers that are not built yet");

  it("in use have the one that vegetation health is from, its licence and its credit", () => {
    const credit = () => rows("Sources in use").get("Digital Earth Africa, NDVI Anomaly")!;
    expect(credit()).toContain("Vegetation health");
    expect(credit()).toContain('<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>');
    // Copernicus asks for the years, and before there is a month there is no last one.
    expect(credit()).toContain("Copernicus Sentinel data”, with the years from 2017 to the one shown, and");
    layer("vegetation-anomaly").period = "2026-11";
    // As pipeline/vegetation/anomaly.py writes it into the tiles.
    expect(credit()).toContain(
      "“Contains modified Copernicus Sentinel data 2017-2026, and Landsat data courtesy of the U.S. Geological Survey”",
    );
  });

  it("in use have the radar's, with the years that are on the map", () => {
    const row = () => rows("Sources in use").get("Digital Earth Africa, Sentinel-1")!;
    expect(row()).toContain("Under water in the rains");
    expect(row()).toContain("Copernicus Sentinel data”, with the years on the map.");
    layer("water-in-rains").period = "2018-2026";
    // As pipeline/flood/rainy_seasons.py writes it into the tiles.
    expect(row()).toContain("“Contains modified Copernicus Sentinel data 2018-2026”");
    // It does not show the floods of towns, so nothing more is planned from it.
    expect([...planned.keys()]).toEqual(["WorldPop"]);
    expect(read().html).toContain("For flood frequency there is none yet.");
  });

  it("name whatever leaves ground blank, with its credit", () => {
    for (const name of ["Digital Earth Africa, Water Observations from Space",
      "World Settlement Footprint 2019", "ESA WorldCover 2021"]) {
      expect(inUse.get(name), name).toMatch(/“Under water in the rains”|both maps of water/);
    }
    // As pipeline/landcover.py writes it into the tiles, and as its files have it.
    expect(inUse.get("ESA WorldCover 2021")).toContain(
      "“ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium”",
    );
  });

  it("say of low ground that it is not for business, with the statement that is asked for", () => {
    const row = inUse.get("FABDEM V1-2")!;
    expect(row).toContain("Low ground");
    expect(row).toContain('<a href="https://creativecommons.org/licenses/by-nc-sa/4.0/">');
    expect(row).toMatch(/not for commercial use/i);
    // As pipeline/terrain/fabdem.py writes it into the tiles.
    expect(row).toContain("© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018");
  });

  it("that are only planned have no part in it", () => {
    expect([...planned.values()].join()).not.toMatch(/vegetation/i);
    expect([...planned.keys()].join()).not.toContain("Sentinel-2");
  });

  it("are either in use or planned, and not both", () => {
    expect(inUse.size).toBeGreaterThan(0);
    expect(planned.size).toBeGreaterThan(0);
    for (const name of planned.keys()) expect([...inUse.keys()]).not.toContain(name);
  });
});
