/**
 * Reading tiles over a connection that drops. lib/tiles.ts says why a failure
 * must not be passed on at once: the library that asked would remember it.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { PatientSource } from "@/lib/tiles";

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
