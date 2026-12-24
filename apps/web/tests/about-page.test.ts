/**
 * What the site says of itself, on every day it will see. The About page used to
 * say that the map shows where satellites have seen water. The first layers to
 * be on it were two others, and one of them is dark along every stream: whoever
 * had read that sentence would have taken it for observed water.
 */
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

import About from "@/app/about/page";
import { bundledManifest, type Layer } from "@/lib/manifest";
import { whatTheyShow } from "@/lib/shows";

vi.mock("@/lib/manifest", async (original) => {
  const real = await original<typeof import("@/lib/manifest")>();
  // A copy, for the tests to write in.
  return { ...real, bundledManifest: structuredClone(real.bundledManifest) };
});

/** The page as a reader sees it, on a day when these layers are ready. */
function read(...ready: string[]): string {
  for (const l of bundledManifest.layers) l.status = ready.includes(l.id) ? "ready" : "pending";
  return renderToStaticMarkup(createElement(About)).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
}

const ALL = bundledManifest.layers.map((l) => l.id);
const FIRST = ["terrain-susceptibility", "vegetation-anomaly"];
const SEEN = ["water-seen", ...FIRST];
const WATER = "It shows where satellites have seen water. They pass about once a week";

beforeEach(() => {
  for (const l of bundledManifest.layers) l.status = "pending";
});

describe("the About page", () => {
  it("promises everything while nothing is ready, and claims nothing", () => {
    const text = read();
    expect(text).toContain(
      "Once its layers are built, it will show where satellites have seen water, which ground lies low beside a stream, how green the land is against earlier years, how often a flood has been seen and who lives in the flood zone.",
    );
    expect(text).not.toContain("It shows");
    expect(text).toContain("None of the layers from satellites is published yet.");
  });

  it("says what is on the map, and that water is not", () => {
    const text = read(...FIRST);
    expect(text).toContain(
      "It shows which ground lies low beside a stream and how green the land is against earlier years. Once the other layers are built, it will show where satellites have seen water, how often a flood has been seen and who lives in the flood zone.",
    );
    expect(text).not.toContain(WATER);
    expect(text).toContain("Where satellites have seen water is not on it yet");
    expect(text).toContain(
      "The layer of low ground does not say where water was seen, or where it will flood. " +
        "Water collects where it is low.",
    );
    expect(text).toContain("Not all of the layers from satellites are published yet.");
  });

  it("says that it shows water once it does, and what is missing from it", () => {
    const text = read(...SEEN);
    expect(text).toContain(WATER);
    expect(text).toContain("floods in towns, and floods that last hours, are mostly missing");
    expect(text).toContain("So towns are left blank");
    // How often a flood has been seen is something else, and still to come.
    expect(text).toContain(
      "Once the other layers are built, it will show how often a flood has been seen and who lives in the flood zone.",
    );
    expect(text).not.toContain("is not on it yet");
  });

  it("promises nothing once everything is there", () => {
    const text = read(...ALL);
    expect(text).toContain(WATER);
    expect(text).not.toContain("Once");
    expect(text).not.toContain("published yet");
  });

  it("warns on every day that a place with nothing on it may still flood", () => {
    for (const ready of [[], FIRST, SEEN, ["flood-frequency"], ALL]) {
      expect(read(...ready)).toMatch(/a place with nothing on the map,? may still flood/);
    }
  });
});

describe("what a layer shows", () => {
  it("is known of every layer, so that none is left out of the sentence", () => {
    for (const l of bundledManifest.layers) expect(whatTheyShow([l]), l.id).not.toBe("");
    expect(whatTheyShow([{ id: "another" } as Layer])).toBe("");
  });
});
