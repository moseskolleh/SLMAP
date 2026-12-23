/** The addresses the site gives out for itself. */
import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

import Link from "@/components/Link";
import { DATA_DIR } from "@/lib/server-data";
import { ISSUES, KRIO_ISSUES, pageMeta, pagePath } from "@/lib/site";

it("sends people to issue forms that exist", () => {
  const forms = path.join(DATA_DIR, "..", ".github", "ISSUE_TEMPLATE");
  for (const url of [ISSUES, KRIO_ISSUES]) {
    // GitHub opens a blank issue for a form it does not have, and says nothing.
    expect(fs.readdirSync(forms)).toContain(new URL(url).searchParams.get("template"));
  }
});

describe("the path of a page", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("ends in a slash in the static export, where the other form is a redirect", () => {
    vi.stubEnv("SLMAP_STATIC_EXPORT", "1");
    expect(pagePath("/data")).toBe("/data/");
    expect(pagePath("/")).toBe("/");
  });

  it("does not on a server", () => {
    vi.stubEnv("SLMAP_STATIC_EXPORT", "");
    expect(pagePath("/data")).toBe("/data");
  });

  it("is what a link leads to, with the rest of the address after it", () => {
    const leadsTo = (href: string) => Link({ href }).props.href;
    vi.stubEnv("SLMAP_STATIC_EXPORT", "1");
    expect(leadsTo("/districts/SL0206")).toBe("/districts/SL0206/");
    expect(leadsTo("/data#sources")).toBe("/data/#sources");
    expect(leadsTo("/?unit=SL0206&z=9")).toBe("/?unit=SL0206&z=9");
    vi.stubEnv("SLMAP_STATIC_EXPORT", "");
    expect(leadsTo("/data#sources")).toBe("/data#sources");
    // For another site there is <a>, which leaves the address as it is.
    expect(() => leadsTo("https://example.org/")).toThrow(/root-relative/);
  });
});

it("gives every page a picture, its own words and its own address", () => {
  const meta = pageMeta({ title: "Falaba", description: "A district.", path: "/districts/SL0206" });
  expect(meta.alternates?.canonical).toBe("/districts/SL0206");
  expect(meta.openGraph).toMatchObject({
    title: "Falaba",
    description: "A district.",
    url: "/districts/SL0206",
    images: [{ url: "/og/home.png", width: 1200, height: 630 }],
  });
});
