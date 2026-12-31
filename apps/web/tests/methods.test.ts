import { describe, expect, it } from "vitest";

import { bundledManifest } from "@/lib/manifest";
import { methodsPages } from "@/lib/methods";

describe("the methods pages", () => {
  const pages = methodsPages();

  it("each have a title and the question they answer, in one sentence", () => {
    for (const p of pages) {
      expect(p.title, p.slug).not.toMatch(/\.md$/);
      expect(p.question, p.slug).toMatch(/^[A-Z][^\n]+\?$/);
    }
  });

  it("come in the order of the map's panel, then what lies over and under the layers", () => {
    const layers = bundledManifest.layers.map((l) => l.methods);
    expect(pages.slice(0, layers.length).map((p) => p.slug)).toEqual(layers);
    expect(pages.slice(layers.length).map((p) => p.slug)).toEqual([
      "admin-boundaries",
      "places",
      "reported-floods",
    ]);
  });

  it("say which layers are not built yet, and what each is called on the map", () => {
    const low = pages.find((p) => p.slug === "terrain-susceptibility")!;
    expect(low).toMatchObject({ onMap: "Low ground", pending: true });
    expect(pages.find((p) => p.slug === "places")).toMatchObject({ onMap: undefined, pending: false });
  });
});
