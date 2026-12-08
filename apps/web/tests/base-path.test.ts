/**
 * The base path. On GitHub Pages the site lives at /SLMAP/, and a
 * root-relative URL that misses the prefix points at a different site.
 */
import { describe, expect, it } from "vitest";
import { BASE_PATH, withBase } from "@/lib/base-path";

describe("withBase", () => {
  it("leaves a path alone at a domain root", () => {
    expect(withBase("/api/manifest", "")).toBe("/api/manifest");
    expect(withBase("/", "")).toBe("/");
  });

  it("prefixes a path under a project site", () => {
    expect(withBase("/api/manifest", "/SLMAP")).toBe("/SLMAP/api/manifest");
    expect(withBase("/api/boundaries/adm2.json", "/SLMAP")).toBe(
      "/SLMAP/api/boundaries/adm2.json",
    );
  });

  it("keeps the trailing slash on the home page, which is a directory there", () => {
    expect(withBase("/", "/SLMAP")).toBe("/SLMAP/");
  });

  it("refuses a relative path, which would resolve against whatever page is open", () => {
    expect(() => withBase("api/manifest", "/SLMAP")).toThrow(/root-relative/);
    expect(() => withBase("", "")).toThrow(/root-relative/);
  });

  it("defaults to the build's base path", () => {
    // The test run sets none, which is the server deployment's case.
    expect(BASE_PATH).toBe(process.env.NEXT_PUBLIC_BASE_PATH ?? "");
    expect(withBase("/sw.js")).toBe(`${BASE_PATH}/sw.js`);
  });
});
