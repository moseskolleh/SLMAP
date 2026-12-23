/**
 * The files people take away. ROADMAP 7.4. What matters is that each still
 * says what it is once it has left the page: its source, its licence and, for
 * the chiefdoms, that they are not today's.
 */
import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { GET, generateStaticParams } from "@/app/downloads/[file]/route";
import { CITATION } from "@/lib/citation";
import { downloads, size } from "@/lib/downloads";
import { DATA_DIR } from "@/lib/server-data";

const all = downloads();
const at = (href: string) => all.find((d) => d.href === href)!;

/** Good enough for these files: the only quoted commas are in `source`. */
const rows = (href: string) => {
  const [head, ...lines] = at(href).body.replace("\uFEFF", "").trimEnd().split("\r\n");
  const columns = head.split(",");
  return lines.map((line) => {
    const cells = [...line.matchAll(/("(?:[^"]|"")*"|[^,]*)(?:,|$)/g)].map((m) => m[1]);
    return Object.fromEntries(columns.map((c, i) => [c, cells[i]]));
  });
};

describe("the maps", () => {
  it.each(["adm1", "adm2", "adm3"])("has %s as committed, and says where it is from", (level) => {
    const file = JSON.parse(at(`/api/boundaries/${level}.json`).body);
    const committed = JSON.parse(fs.readFileSync(path.join(DATA_DIR, `sle-${level}.geojson`), "utf8"));
    expect(file.features).toEqual(committed.features);
    expect(file.source).toContain("OCHA COD-AB");
    expect(file.licence).toBe("CC BY-IGO");
    expect(file.licence_url).toMatch(/^https:\/\/creativecommons\.org\//);
  });

  it("carries the warning about the chiefdoms, in the file and beside it", () => {
    const chiefdoms = at("/api/boundaries/adm3.json");
    expect(JSON.parse(chiefdoms.body).warning).toContain("190 chiefdoms");
    expect(chiefdoms.warning).toContain("190 chiefdoms");
    expect(chiefdoms.saveAs).toContain("before-2017");
    expect(JSON.parse(at("/api/boundaries/adm2.json").body).warning).toBeUndefined();
  });
});

describe("the tables", () => {
  it("has the districts, and no figure for anything smaller", () => {
    const table = rows("/downloads/districts.csv");
    expect(table).toHaveLength(16);
    expect(table.find((r) => r.pcode === "SL0206")).toMatchObject({
      district: "Falaba",
      province: "Northern",
      licence: "CC BY-IGO",
    });
    for (const r of table) expect(r.pcode).toMatch(/^SL\d{4}$/);
  });

  it("keeps the two licences in two files", () => {
    const osm = rows("/downloads/places-osm.csv");
    expect(osm.length).toBeGreaterThan(7000);
    expect(new Set(osm.map((r) => r.licence))).toEqual(new Set(["ODbL-1.0"]));
    expect(new Set(osm.map((r) => r.source))).toEqual(new Set(["© OpenStreetMap contributors"]));
    for (const r of osm) expect(r.osm_id).toMatch(/^(node|way)\/\d+$/);

    const freetown = rows("/downloads/places-freetown.csv");
    expect(new Set(freetown.map((r) => r.licence))).toEqual(new Set(["CC BY-IGO"]));
    for (const r of freetown) expect(r.source).not.toContain("OpenStreetMap");
    expect(freetown.filter((r) => r.position === "approximate").map((r) => r.name)).toEqual(["Culvert"]);
  });

  it("is served as text, under the name it was given and no other", async () => {
    const call = (file: string) =>
      GET(new Request("http://localhost/"), { params: Promise.resolve({ file }) });
    for (const { file } of generateStaticParams()) {
      const res = await call(file);
      expect(res.headers.get("Content-Type")).toBe("text/csv; charset=utf-8");
    }
    expect((await call("../data/manifest.json")).status).toBe(404);
  });
});

it("says how large each is, rounded as a phone does it", () => {
  expect(size(300)).toBe("1 KB");
  expect(size(896_845)).toBe("897 KB");
  expect(size(1_699_262)).toBe("1.7 MB");
});

it("takes the name and version to cite from CITATION.cff", () => {
  const cff = fs.readFileSync(path.join(DATA_DIR, "..", "CITATION.cff"), "utf8");
  for (const word of [...CITATION.author.split(" "), CITATION.title, CITATION.version]) {
    expect(cff).toContain(word);
  }
});
