/**
 * The data page on the day the first layer is published. ROADMAP 7.4. Nothing
 * is published yet, so without this the part that lists a layer's files would
 * be seen working for the first time by the people it was written for.
 */
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import type { Layer } from "@/lib/manifest";

const FILE = {
  url: "layers/flood-frequency-2026-09.tif",
  format: "COG",
  bytes: 12_345_678,
  sha256: "ab".repeat(32),
  licence: "CC BY 4.0",
} as const;

vi.mock("@/lib/manifest", async (original) => {
  const real = await original<typeof import("@/lib/manifest")>();
  const layers = real.bundledManifest.layers.map(
    (l): Layer =>
      l.id === "flood-frequency"
        ? { ...l, status: "ready", citation: "Salone Watch (2026), flood frequency", downloads: [FILE] }
        : l,
  );
  return { ...real, bundledManifest: { ...real.bundledManifest, layers } };
});

describe("a layer that has been published", () => {
  it("is listed with its files, their licence and checksum, and how to cite it", async () => {
    const { default: Data } = await import("@/app/data/page");
    const { bundledManifest } = await import("@/lib/manifest");
    const page = renderToStaticMarkup(createElement(Data));

    expect(page).toContain(`href="${bundledManifest.cdn}/${FILE.url}"`);
    expect(page).toContain("12.3 MB");
    expect(page).toContain(FILE.sha256);
    expect(page).toContain("Cite as: Salone Watch (2026), flood frequency");
    expect(page).toContain('href="/methods/flood-frequency"');
    expect(page).not.toContain("None is published yet");
    // The other three are still not there, and are not listed as if they were.
    expect(page.match(/SHA-256/g)).toHaveLength(1);
  });
});
