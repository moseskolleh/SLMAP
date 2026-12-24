/**
 * Reading tiles over a connection that drops, and keeping what was read for
 * when there is none. lib/tiles.ts says why a failure must not be passed on at
 * once: the library that asked would remember it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  COUNTRY_TILES,
  KeptSource,
  PAST_THE_EDGE,
  PatientSource,
  SHELF,
  Tiles,
} from "@/lib/tiles";
import { COUNTRY } from "@/lib/url-state";

import { smallLayer } from "../e2e/small-layer.mjs";
import { smallMap } from "../e2e/small-map.mjs";
import { FakeCaches } from "./cache-storage";

const URL_ = "https://tiles.example/map.pmtiles";
const bytes = () =>
  new Response(new Uint8Array([1, 2, 3]), { status: 206, headers: { "Content-Length": "3" } });
const lost = () => Promise.reject(new TypeError("Failed to fetch"));

/** A network that gives these answers, in order. */
function network(...answers: (() => Promise<Response> | Response)[]) {
  const fetch = vi.fn(async () => answers[Math.min(fetch.mock.calls.length, answers.length) - 1]());
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

const read = (signal?: AbortSignal) => new PatientSource(URL_, [1, 1]).getBytes(0, 3, signal);

describe("a read of a tile file", () => {
  it("is tried again after the connection drops", async () => {
    const fetch = network(lost, lost, bytes);
    expect(new Uint8Array((await read()).data)).toEqual(new Uint8Array([1, 2, 3]));
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("is tried again when the server is busy", async () => {
    const fetch = network(() => new Response("", { status: 503 }), bytes);
    await read();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("gives up after the third", async () => {
    const fetch = network(lost);
    await expect(read()).rejects.toThrow("Failed to fetch");
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it("does not ask again for a file that is not there", async () => {
    const fetch = network(() => new Response("", { status: 404 }));
    await expect(read()).rejects.toThrow("404");
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("says so at once when the device is offline", async () => {
    vi.stubGlobal("navigator", { onLine: false });
    const fetch = network(lost);
    await expect(read()).rejects.toThrow("Failed to fetch");
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("stops when the reader has moved on", async () => {
    const abort = new AbortController();
    const fetch = network(() => {
      setTimeout(() => abort.abort(), 0);
      return lost();
    });
    await expect(new PatientSource(URL_, [20]).getBytes(0, 3, abort.signal)).rejects.toThrow();
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("a file that was replaced since the last visit", () => {
  /** The whole of it, which is what a server sends when a browser asks for a
   *  part "if it is still the one I have", and it is not. */
  const all = () => new Response(new Uint8Array(9), { status: 200, headers: { "Content-Length": "9" } });

  it("is asked for again, past what the browser still has of the old one", async () => {
    const fetch = network(all, bytes);
    expect(new Uint8Array((await read()).data)).toEqual(new Uint8Array([1, 2, 3]));
    const cache = fetch.mock.calls.map((call: unknown[]) => (call[1] as RequestInit).cache);
    expect(cache).toEqual([undefined, "reload"]);
  });

  it("is given up when the server never sends a part: then it cannot", async () => {
    const fetch = network(all);
    await expect(read()).rejects.toThrow("HTTP Byte Serving");
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("lets go of the whole file, which can be tens of megabytes", async () => {
    const signals: AbortSignal[] = [];
    vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
      signals.push(init.signal!);
      return signals.length === 1 ? all() : bytes();
    });
    await read();
    expect(signals.map((s) => s.aborted)).toEqual([true, false]);
  });
});

// --- the background map ----------------------------------------------------------

const ORIGIN = "https://slmap.example";
const FILE = `${ORIGIN}/map.pmtiles`;

/**
 * A server with one file on it that answers for its parts. `asked` is what it
 * was asked for. `put` replaces the file, and `up` is the connection.
 */
function server(file: Buffer = smallMap()) {
  const state = {
    up: true,
    file,
    etag: '"1"' as string | null,
    asked: [] as string[],
    put(next: Buffer, etag: string | null) {
      state.file = next;
      state.etag = etag;
    },
  };
  vi.stubGlobal("fetch", async (_url: string, init: { headers: Headers }) => {
    if (!state.up) throw new TypeError("Failed to fetch");
    const range = init.headers.get("range")!;
    state.asked.push(range);
    const [start, end] = range.slice("bytes=".length).split("-").map(Number);
    const part = state.file.subarray(start, end + 1);
    return new Response(new Uint8Array(part), {
      status: 206,
      headers: { "Content-Length": String(part.length), ...(state.etag && { ETag: state.etag }) },
    });
  });
  vi.stubGlobal("navigator", {
    get onLine() {
      return state.up;
    },
  });
  return state;
}

/** What MapLibre asks for, and what it gets. */
const ask = (tiles: Tiles, what: string, type: "json" | "arrayBuffer" = "arrayBuffer") =>
  tiles.load({ url: `pmtiles://${what}`, type }, new AbortController());
const tile = async (tiles: Tiles, zxy: string) =>
  Buffer.from((await ask(tiles, `${FILE}/${zxy}`)).data as Uint8Array).toString("latin1");

// Bo, which the small map has close by, and Kabala, which it has from afar.
const BO = "12/1914/1957";
const KABALA = "12/1916/1938";

/** Lets everything that is not waited for come to its end. */
const settle = () => new Promise((done) => setTimeout(done, 5));

describe("the edge of the background map", () => {
  it("is an error, for it is an error that sends MapLibre to the coarser tile", async () => {
    server();
    const tiles = new Tiles(FILE);
    expect(await tile(tiles, BO)).toContain("residential");
    await expect(tile(tiles, KABALA)).rejects.toThrow(PAST_THE_EDGE);
  });

  it("is not mentioned when the map asks what there is", async () => {
    // Told where the file ends, MapLibre asks for nothing beyond it, and draws
    // nothing there either.
    server();
    expect((await ask(new Tiles(FILE), FILE, "json")).data).not.toHaveProperty("bounds");
  });

  it("is where the data ends, in a layer of data: nothing there is an answer", async () => {
    server();
    const tiles = new Tiles("https://slmap.example/another.pmtiles");
    expect((await ask(tiles, FILE, "json")).data).toHaveProperty("bounds");
    expect(await tile(tiles, KABALA)).toBe("");
  });
});

describe("what is kept of the background map", () => {
  let storage: FakeCaches;
  beforeEach(() => {
    storage = new FakeCaches(ORIGIN);
    vi.stubGlobal("caches", storage);
  });

  it("is what was looked at, and it is there without a connection", async () => {
    const net = server();
    await tile(new Tiles(FILE, true), BO);
    await settle();
    net.up = false;
    // Another visit: a page that has read nothing yet.
    const later = new Tiles(FILE, true);
    expect(await tile(later, BO)).toContain("residential");
    // Not Kabala's own tile, nor any other that was not looked at.
    await expect(tile(later, "11/957/978")).rejects.toThrow("Failed to fetch");
  });

  it("is not fetched twice", async () => {
    const net = server();
    await tile(new Tiles(FILE, true), BO);
    await settle();
    net.asked.length = 0;
    await tile(new Tiles(FILE, true), BO);
    await settle();
    // Only the start of the file, to see whether it is still the same one.
    expect(net.asked).toEqual(["bytes=0-16383"]);
  });

  it("is nothing for a page in a frame, or for a layer of data", async () => {
    server();
    await tile(new Tiles(FILE), BO);
    await tile(new Tiles("https://slmap.example/another.pmtiles", true), BO);
    await settle();
    expect(storage.all.size).toBe(0);
  });

  it("has the whole country, whatever was looked at", async () => {
    const net = server();
    await new Tiles(FILE, true).keepCountry();
    await settle();
    net.up = false;
    const later = new Tiles(FILE, true);
    for (const zxy of COUNTRY_TILES) expect(await tile(later, zxy)).toContain("ocean");
  });

  it("goes when the file is replaced, and the page moves on to the new one", async () => {
    const net = server();
    await tile(new Tiles(FILE, true), BO);
    await settle();
    const before = storage.paths(SHELF);

    // The same map with something in front, so that every part has moved.
    const next = smallMap({ about: "another edition" });
    net.put(next, '"2"');
    const page = new Tiles(FILE, true);
    // Begun from what was kept, with no wait for the network.
    expect(await tile(page, BO)).toContain("residential");
    await settle();
    // A part that was not kept: where it was in the old file is something else
    // in the new one, and it is the right tile all the same.
    expect(await tile(page, "11/957/978")).toContain("residential");
    await settle();
    for (const path of storage.paths(SHELF).slice(1)) expect(before).not.toContain(path);
    net.up = false;
    expect(await tile(new Tiles(FILE, true), "11/957/978")).toContain("residential");
    await expect(tile(new Tiles(FILE, true), BO)).rejects.toThrow("Failed to fetch");
  });

  it("goes as well when the replacement shows in a tile first", async () => {
    // The start of the file came out of the browser's own cache, and is old.
    const net = server();
    const page = new Tiles(FILE, true);
    await tile(page, BO);
    await settle();
    net.put(smallMap({ about: "another edition" }), '"2"');
    expect(await tile(page, "11/957/978")).toContain("residential");
    await settle();
    net.up = false;
    expect(await tile(new Tiles(FILE, true), "11/957/978")).toContain("residential");
  });

  it("is not used by a page that was opened before the file was replaced", async () => {
    // Another tab has moved on to the new file, and what is kept with it.
    const net = server(Buffer.from("the old file"));
    const shelf = await storage.open(SHELF);
    await shelf.put(
      `${FILE}?bytes=4-3`,
      new Response(new Uint8Array(3), { headers: { ETag: '"2"' } }),
    );
    const { data } = await new KeptSource(new PatientSource(FILE)).getBytes(4, 3, undefined, '"1"');
    expect(Buffer.from(data).toString()).toBe("old");
    expect(net.asked).toEqual(["bytes=4-6"]);
  });

  it("is nothing when the server does not say which file it is", async () => {
    const net = server();
    net.etag = 'W/"1"';
    expect(await tile(new Tiles(FILE, true), BO)).toContain("residential");
    await settle();
    expect(storage.paths(SHELF)).toEqual([]);
  });

  it("does not grow for ever, and what goes is what was not used for longest", async () => {
    const start = new Uint8Array(200);
    new DataView(start.buffer).setBigUint64(56, 100n, true); // tiles from byte 100
    const net = server(Buffer.concat([start, Buffer.alloc(100_000)]));
    const read = (source: KeptSource, offset: number) =>
      source.getBytes(offset, 10, undefined, '"1"').then(settle);
    const offsets = () => storage.paths(SHELF).map((p) => Number(/=(\d+)/.exec(p)![1]));

    const source = new KeptSource(new PatientSource(FILE), 10);
    await source.getBytes(0, 200).then(settle);
    await read(source, 50); // a part of the index
    for (let i = 1; i <= 10; i++) await read(source, i * 1000);
    expect(offsets()).toHaveLength(12);
    await read(source, 1000); // looked at again
    await read(source, 11_000);
    expect(offsets()).toEqual([0, 50, 4000, 5000, 6000, 7000, 8000, 9000, 10_000, 1000, 11_000]);
    expect(net.asked).toHaveLength(13);
  });

  it("is no condition: without storage the map is read as ever", async () => {
    server();
    vi.stubGlobal("caches", {
      open: () => Promise.reject(new DOMException("denied", "SecurityError")),
      delete: () => Promise.reject(new DOMException("denied", "SecurityError")),
    });
    expect(await tile(new Tiles(FILE, true), BO)).toContain("residential");
    vi.stubGlobal("caches", undefined);
    expect(await tile(new Tiles(FILE, true), BO)).toContain("residential");
  });
});

describe("the start of a layer's file", () => {
  const LAYER = `${ORIGIN}/vegetation-anomaly.pmtiles`;
  const layerTile = (tiles: Tiles, zxy: string) => ask(tiles, `${LAYER}/${zxy}`);

  it("is reported once, and again when the file is another one", async () => {
    const net = server();
    const reads: boolean[] = [];
    const tiles = new Tiles(FILE, false, (replaced) => reads.push(replaced));
    await ask(tiles, LAYER, "json");
    await layerTile(tiles, BO);
    expect(reads).toEqual([false]);

    // The next month, under the same name, while the page is open.
    net.put(smallMap(), '"2"');
    await layerTile(tiles, "6/29/30");
    expect(reads).toEqual([false, true]);
    await layerTile(tiles, BO);
    expect(reads).toEqual([false, true]);
  });

  it("is not reported of the background map, which the manifest dates nothing of", async () => {
    server();
    const reads: boolean[] = [];
    await tile(new Tiles(FILE, false, (replaced) => reads.push(replaced)), BO);
    expect(reads).toEqual([]);
  });
});

describe("a picture of a layer, which the map and the lines over its gaps both want", () => {
  const LAYER = `${ORIGIN}/vegetation-anomaly.pmtiles`;
  const [HAS, HAS_NOT] = ["#8c510a", "#01665e"];
  const picture = (tiles: Tiles, zxy: string, abort = new AbortController()) =>
    tiles.load({ url: `pmtiles://${LAYER}/${zxy}`, type: "image" }, abort);
  const drawn = (tiles: Tiles, zxy: string, abort = new AbortController()) => {
    const [z, x, y] = zxy.split("/").map(Number);
    return tiles.drawnAt(LAYER, z, x, y, abort);
  };

  it("is read once", async () => {
    const net = server(smallLayer(HAS, HAS_NOT));
    const tiles = new Tiles(FILE);
    const [mine, theirs] = await Promise.all([picture(tiles, "10/478/489"), drawn(tiles, "10/478/489")]);
    expect(theirs.data).toBe(mine.data);
    await drawn(tiles, "10/478/489");
    // The start of the file, with its index, and the picture.
    expect(net.asked).toHaveLength(2);
  });

  it("is still read for the one when the other has gone", async () => {
    server(smallLayer(HAS, HAS_NOT));
    const tiles = new Tiles(FILE);
    const gone = new AbortController();
    const mine = picture(tiles, "10/478/489", gone);
    mine.catch(() => {});
    const theirs = drawn(tiles, "10/478/489");
    gone.abort();
    expect((await theirs).data).toBeTruthy();
  });

  it("is asked for again after it was lost", async () => {
    const net = server(smallLayer(HAS, HAS_NOT));
    vi.stubGlobal("navigator", { onLine: false }); // so that it is lost at once
    const tiles = new Tiles(FILE);
    await picture(tiles, "8/119/122");
    net.up = false;
    await expect(picture(tiles, "10/478/489")).rejects.toThrow("Failed to fetch");
    net.up = true;
    expect((await picture(tiles, "10/478/489")).data).toBeTruthy();
  });

  it("is a part of the deepest one, where the map is closer than the layer goes", async () => {
    server(smallLayer(HAS, HAS_NOT));
    const tiles = new Tiles(FILE);
    const deepest = await drawn(tiles, "10/478/489");
    expect(deepest).toMatchObject({ left: 0, top: 0, side: 1 });
    // Two zooms closer, and the last but one from the left, in the top row.
    const closer = await drawn(tiles, "12/1914/1956");
    expect(closer).toEqual({ data: deepest.data, left: 0.5, top: 0, side: 0.25 });
  });

  it("is not said to be empty where the layer has not begun", async () => {
    server(smallLayer(HAS, HAS_NOT));
    await expect(drawn(new Tiles(FILE), "5/14/15")).rejects.toThrow("begins closer");
  });
});

describe("the tiles with the whole country", () => {
  it("cover it", () => {
    const [west, south, east, north] = COUNTRY;
    const across = (lng: number, z: number) => ((lng + 180) / 360) * 2 ** z;
    const down = (lat: number, z: number) =>
      ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * 2 ** z;
    const wanted: string[] = [];
    for (let x = Math.floor(across(west, 6)); x <= Math.floor(across(east, 6)); x++) {
      for (let y = Math.floor(down(north, 6)); y <= Math.floor(down(south, 6)); y++) {
        wanted.push(`6/${x}/${y}`);
      }
    }
    expect(COUNTRY_TILES).toEqual(wanted);
  });
});
