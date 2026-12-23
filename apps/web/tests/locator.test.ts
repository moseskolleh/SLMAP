/**
 * The small drawing of the districts, used on the district pages and in the
 * picture a shared link unfurls into.
 */
import { describe, expect, it } from "vitest";
import { GET as drawing } from "@/app/districts.svg/route";
import { GET, generateStaticParams } from "@/app/og/[file]/route";
import type { Position } from "@/lib/geo";
import { locator, thin } from "@/lib/locator";
import { unitIndex } from "@/lib/server-data";

describe("thin", () => {
  const wavy: Position[] = [[0, 0], [10, 1], [20, -1], [30, 40], [40, 0]];

  it("keeps the ends and the corners, and drops what makes no difference", () => {
    expect(thin(wavy, 3)).toEqual([[0, 0], [20, -1], [30, 40], [40, 0]]);
    expect(thin(wavy, 100)).toEqual([[0, 0], [40, 0]]);
  });

  it("keeps everything when nothing may move", () => {
    expect(thin(wavy, 0)).toEqual(wavy);
  });

  it("keeps the shape of a ring, whose ends are the same point", () => {
    const square: Position[] = [[0, 0], [0, 9], [9, 9], [9, 0], [0, 0]];
    expect(thin(square, 1)).toEqual(square);
  });
});

describe("the drawing of the districts", () => {
  const map = locator();

  it("has all sixteen, each with a shape", () => {
    expect(map.districts.map((d) => d.pcode)).toEqual(
      unitIndex().filter((u) => u.level === "adm2").map((u) => u.pcode),
    );
    for (const d of map.districts) expect(d.path, d.name).toMatch(/^M\d+ \d+l[-\d ]+z/);
  });

  it("is small enough to be written into a page", () => {
    expect(map.districts.map((d) => d.path).join("").length).toBeLessThan(25_000);
  });

  it("puts places where they are", () => {
    const [fx, fy] = map.at([-13.2342, 8.49]); // Freetown: on the left, half way down
    const [kx, ky] = map.at([-11.55, 9.58]); // Kabala: right of the middle, near the top
    expect(fx / map.width).toBeLessThan(0.1);
    expect(fy / map.height).toBeGreaterThan(0.4);
    expect(kx / map.width).toBeGreaterThan(0.5);
    expect(ky / map.height).toBeLessThan(0.2);
  });
});

describe("GET /districts.svg", () => {
  it("names every district, and says where the lines are from", async () => {
    const res = drawing();
    expect(res.headers.get("Content-Type")).toMatch(/^image\/svg\+xml/);
    const svg = await res.text();
    for (const d of locator().districts) {
      expect(svg).toContain(`<path id="${d.pcode}"`);
      expect(svg).toContain(`<title>${d.name}</title>`);
    }
    expect(svg).toContain("OCHA COD-AB");
    // Shown before the map to a reader who is waiting for the map.
    expect(svg.length).toBeLessThan(30_000);
  });
});

describe("GET /og/[file]", () => {
  const call = (file: string) =>
    GET(new Request(`http://localhost/og/${file}`), { params: Promise.resolve({ file }) });

  it("has a picture for the site and for each district", () => {
    const files = generateStaticParams().map((p) => p.file);
    expect(files).toHaveLength(17);
    expect(files.slice(0, 2)).toEqual(["home.png", "SL0101.png"]);
  });

  it("draws a PNG", async () => {
    const res = await call("SL0206.png");
    expect(res.headers.get("Content-Type")).toBe("image/png");
    const head = new Uint8Array(await res.arrayBuffer()).slice(1, 4);
    expect(new TextDecoder().decode(head)).toBe("PNG");
  });

  it.each(["SL0206", "SL01.png", "SL999.png", "../manifest"])("has none for %j", async (file) => {
    expect((await call(file)).status).toBe(404);
  });
});
