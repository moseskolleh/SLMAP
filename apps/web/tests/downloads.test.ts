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
import { DATA_DIR, floodFile } from "@/lib/server-data";

const all = downloads();
const at = (href: string) => all.find((d) => d.href === href)!;

/** Good enough for these files: what is in quotes has no line break in it. */
const rows = (href: string) => {
  const [head, ...lines] = at(href).body.replace("\uFEFF", "").trimEnd().split("\r\n");
  const columns = head.split(",");
  return lines.map((line) => {
    const cells = [...line.matchAll(/("(?:[^"]|"")*"|[^,]*)(?:,|$)/g)].map((m) =>
      m[1].replace(/^"|"$/g, ""),
    );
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
    for (const r of freetown) {
      expect(r.source, r.name).toBeTruthy();
      expect(r.source).not.toContain("OpenStreetMap");
    }
  });

  it("has a row to each reported flood, which says by itself what it is worth", () => {
    const file = floodFile();
    const table = rows("/downloads/reported-floods.csv");
    const floods = [...file.places, ...file.not_on_map].flatMap((p) => p.floods);
    expect(table).toHaveLength(floods.length);
    for (const r of table) {
      expect(r.licence).toBe("ODbL-1.0");
      expect(r.read_first).toContain("Not a warning");
      expect(r.report_links, r.place).toMatch(/^https?:\/\//);
      expect(r.latest_day, r.place).toMatch(/^20\d\d-\d\d-\d\d$/);
    }

    const at = (id: string) => table.filter((r) => r.id === id);
    expect(at("wilkinson-road")[0]).toMatchObject({
      place: "Wilkinson Road",
      town: "Freetown",
      district_pcode: "SL0402",
      district: "Western Area Urban",
      position: "road",
      osm_id: "way/32916523",
      source: "© OpenStreetMap contributors",
    });
    // The one position that is not from OpenStreetMap says where it is from.
    expect(at("malama")[0]).toMatchObject({ osm_id: "", source: expect.stringContaining("OCHA") });
    // A place on no map is in the table too, with nothing where a position is.
    const lost = table.filter((r) => r.position === "none");
    expect(new Set(lost.map((r) => r.place))).toEqual(new Set(file.not_on_map.map((p) => p.name)));
    for (const r of lost) {
      expect([r.id, r.lat, r.lng, r.osm_id, r.source]).toEqual(["", "", "", "", ""]);
      const { why } = file.not_on_map.find((p) => p.name === r.place)!;
      expect(r.position_note).toBe(why ?? "Not found on a map.");
    }
  });

  it("says of each reported flood what the list says", () => {
    const { places, sources } = floodFile();
    const table = rows("/downloads/reported-floods.csv").filter((r) => r.position !== "none");
    const floods = places.flatMap((p) => p.floods.map((f) => ({ p, f })));
    expect(table).toHaveLength(floods.length);
    for (const [i, { p, f }] of floods.entries()) {
      const reports = f.sources.map((s) => sources[s]);
      expect(table[i]).toMatchObject({
        id: p.id,
        place: p.name,
        town: p.town ?? "",
        lat: String(p.lat),
        lng: String(p.lng),
        position: p.position,
        position_note: p.note ?? "",
        earliest_day: f.day ?? f.from ?? (f.month ? `${f.month}-01` : ""),
        latest_day: f.day ?? f.reported ?? f.to ?? expect.stringContaining(f.month!),
        flooded: (f.flooded ?? []).join("; "),
        parts_named: f.where ?? "",
        reported_by: reports.map((r) => r.by).join("; "),
        report_dates: reports.map((r) => r.date).join("; "),
        report_links: reports.map((r) => r.url).join(" "),
      });
    }
  });

  it("does not make a day out of a month, or out of the day of a report", () => {
    const table = rows("/downloads/reported-floods.csv");
    const kinds = new Set(table.map((r) => r.date_kind));
    expect(kinds).toEqual(new Set(["day", "month", "between", "reported"]));
    for (const r of table) {
      const [from, to] = [r.earliest_day, r.latest_day];
      // The day of a report is not the day of the flood, which may be any before it.
      if (r.date_kind === "reported") expect(from, r.place).toBe("");
      else if (r.date_kind === "day") expect(from, r.place).toBe(to);
      else if (r.date_kind === "between") expect(from < to, r.place).toBe(true);
      else {
        expect([from.slice(0, 7), from.slice(8)]).toEqual([to.slice(0, 7), "01"]);
        // And to its last day, be it the 30th or the 31st, or to the day of the first report.
        const over = new Date(Date.parse(to) + 864e5).getUTCDate() === 1;
        const [first] = r.report_dates.split("; ").sort();
        expect(over ? to <= first : to === first, `${r.place} ${to} ${first}`).toBe(true);
      }
    }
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
