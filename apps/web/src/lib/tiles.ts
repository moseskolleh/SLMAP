/**
 * Reads map tiles out of PMTiles files, over a connection that drops.
 *
 * pmtiles remembers the answer to every read of a file's index, and a failure
 * counts as an answer. One request lost in a tunnel, and that part of the map
 * stayed blank until the page was reloaded, whatever the network did next. So
 * a read that fails is tried again before anyone hears of it, and when the
 * reader asks to try again, everything remembered is forgotten.
 */
import type { AddProtocolAction, GetResourceResponse } from "maplibre-gl";
import {
  EtagMismatch,
  FetchSource,
  PMTiles,
  Protocol,
  type RangeResponse,
  type Source,
} from "pmtiles";

/** How long to wait before the second try, and before the third. */
const WAITS_MS = [800, 2400];

/** A lost connection or a busy server passes. A 404 does not. */
const mayPass = (e: unknown) =>
  e instanceof TypeError || (e instanceof Error && /code: (429|5\d\d)$/.test(e.message));

/** What pmtiles says when it asked for a part and was sent the whole file. */
const gotAllOfIt = (e: unknown) => e instanceof Error && /HTTP Byte Serving/.test(e.message);

export class PatientSource extends FetchSource {
  /** The ETag that the start of the file came with, the last time. */
  private edition?: string;
  private begun = false;

  /**
   * @param onStart Called when the start of the file has been read, for the
   *   first time or from another file than before. `replaced` says which.
   */
  constructor(
    url: string,
    private waits: number[] = WAITS_MS,
    private onStart: (replaced: boolean) => void = () => {},
  ) {
    super(url);
  }

  async getBytes(
    offset: number,
    length: number,
    signal?: AbortSignal,
    etag?: string,
  ): Promise<RangeResponse> {
    const read = await this.patiently(offset, length, signal, etag);
    if (offset === 0 && !(this.begun && read.etag === this.edition)) {
      const replaced = this.begun;
      this.begun = true;
      this.edition = read.etag;
      this.onStart(replaced);
    }
    return read;
  }

  /**
   * One read, and a second one if the file was replaced since the last visit.
   *
   * The browser may still have parts of the old file. It then asks for this
   * part on the condition that the file is the same, and where it is not the
   * server sends all of the new one, tens of megabytes. pmtiles will not have
   * that. Asked again, past what the browser has, the server sends the part.
   */
  private async once(
    offset: number,
    length: number,
    signal?: AbortSignal,
    etag?: string,
  ): Promise<RangeResponse> {
    const mine = new AbortController();
    const stop = () => mine.abort(signal?.reason);
    if (signal?.aborted) stop();
    signal?.addEventListener("abort", stop);
    try {
      return await super.getBytes(offset, length, mine.signal, etag);
    } catch (e) {
      // Whatever is still coming in, nobody is going to read it.
      mine.abort();
      if (this.mustReload || !gotAllOfIt(e)) throw e;
      this.mustReload = true;
      return this.once(offset, length, signal, etag);
    } finally {
      signal?.removeEventListener("abort", stop);
    }
  }

  private async patiently(
    offset: number,
    length: number,
    signal?: AbortSignal,
    etag?: string,
  ): Promise<RangeResponse> {
    for (const wait of this.waits) {
      try {
        return await this.once(offset, length, signal, etag);
      } catch (e) {
        // With no network at all, waiting only puts off saying so.
        if (signal?.aborted || !mayPass(e) || navigator.onLine === false) throw e;
        await new Promise((done) => setTimeout(done, wait));
        // The reader may have moved on while we waited.
        signal?.throwIfAborted();
      }
    }
    return this.once(offset, length, signal, etag);
  }
}

/** Where the background map is kept. Not under "slmap-": what starts with that
 *  is the service worker's, which clears out all that is not of its version. */
export const SHELF = "salone-watch-background";

/** How many parts of it. A screen takes five to ten of them, and five hundred
 *  come to about ten megabytes. */
const MOST_KEPT = 500;

/**
 * Keeps what is read of a file on the device. It is for the background map:
 * whoever looked at a village before leaving Freetown can look at it again on
 * the road, with no connection, and on a slow one does not wait for it twice.
 *
 * This is not in the service worker, with the rest of what is kept, for two
 * reasons. The browser does not let a worker store an answer that is part of a
 * file (206), and on a first visit the map is drawn before there is a worker.
 *
 * A part is of no use without the index of the same file. So each is kept with
 * the file's ETag, and when the file is replaced all of them go. A server that
 * sends no ETag, or a weak one, gets nothing kept.
 */
export class KeptSource implements Source {
  /** The ETag of the file that the kept parts are from. */
  private version?: string;
  /** Where the index of that file ends and its tiles begin. */
  private tilesFrom = 0;
  /** How many more fit before the shelf has to be gone through. */
  private room = 0;

  constructor(
    private from: Source,
    private most = MOST_KEPT,
  ) {}

  getKey = () => this.from.getKey();

  async getBytes(
    offset: number,
    length: number,
    signal?: AbortSignal,
    etag?: string,
  ): Promise<RangeResponse> {
    const kept = await this.find(offset, length, etag);
    if (offset === 0) {
      // The start of the file, with its index. The kept one will do to begin
      // with. Behind it comes today's, which says whether the file is still
      // the same.
      const fresh = this.from.getBytes(offset, length, signal).then(async (read) => {
        await this.renew(length, read);
        return read;
      });
      if (!kept) return fresh;
      fresh.catch(() => {});
      return kept;
    }
    if (kept) return kept;
    try {
      const read = await this.from.getBytes(offset, length, signal, etag);
      void this.put(offset, length, read);
      return read;
    } catch (e) {
      // The file was replaced after its index was read. pmtiles now asks for
      // the index again, and must not be handed the same one.
      if (e instanceof EtagMismatch && etag === this.version) await this.clear();
      throw e;
    }
  }

  private address = (offset: number, length: number) =>
    `${this.getKey()}?bytes=${offset}-${length}`;

  private async find(offset: number, length: number, etag?: string) {
    try {
      const shelf = await caches.open(SHELF);
      const kept = await shelf.match(this.address(offset, length));
      const version = kept?.headers.get("ETag");
      if (!kept || !version || (etag && etag !== version)) return undefined;
      const data = await kept.clone().arrayBuffer();
      if (offset === 0) this.know(version, data);
      // To the end of the queue: what was used last goes last.
      shelf.put(this.address(offset, length), kept).catch(() => {});
      return { data, etag: version };
    } catch {
      return undefined; // Storage is off, so nothing was kept.
    }
  }

  private know(version: string, start: ArrayBuffer) {
    this.version = version;
    this.tilesFrom = Number(new DataView(start).getBigUint64(56, true));
  }

  private async renew(length: number, read: RangeResponse) {
    if (read.etag === this.version) return;
    await this.clear();
    if (!read.etag) return;
    this.know(read.etag, read.data);
    await this.put(0, length, read);
  }

  private async put(offset: number, length: number, { data, etag }: RangeResponse) {
    if (!etag || etag !== this.version) return;
    // A copy, made before anything is waited for: the map takes the original.
    const copy = new Response(data, { headers: { ETag: etag } });
    try {
      const shelf = await caches.open(SHELF);
      if (this.room <= 0) await this.makeRoom(shelf);
      this.room--;
      await shelf.put(this.address(offset, length), copy);
    } catch {
      // The disk is full, or storage is off. The map has its answer all the same.
    }
  }

  /** What was not used for longest goes, and a fifth of the shelf at a time.
   *  Never the index: it is small, and without it no tile can be found. */
  private async makeRoom(shelf: Cache) {
    const isTile = ({ url }: Request) =>
      Number(/\?bytes=(\d+)/.exec(url)?.[1]) >= this.tilesFrom;
    const tiles = (await shelf.keys()).filter(isTile);
    const over = tiles.length >= this.most ? tiles.length - Math.floor(this.most * 0.8) : 0;
    await Promise.all(tiles.slice(0, over).map((r) => shelf.delete(r)));
    this.room = this.most - (tiles.length - over);
  }

  private async clear() {
    this.version = undefined;
    this.room = 0;
    try {
      await caches.delete(SHELF);
    } catch {
      // Storage is off, so there is nothing to clear.
    }
  }
}

const FILE = /^pmtiles:\/\/(.+?)(?:\/\d+\/\d+\/\d+)?$/;

/** What the error says when the background has no tile where one was asked for. */
export const PAST_THE_EDGE = "past the edge of the background map";

/** The tiles that between them show the whole country, at the zoom where the
 *  map starts. tests/tiles.test.ts holds them to that. */
export const COUNTRY_TILES = ["6/29/30", "6/30/30"];

/** How many pictures of a layer are held for whoever else wants them. A screen
 *  has ten to thirty. */
const HELD = 48;

export class Tiles {
  private protocol = new Protocol();
  /** The pictures that were read last. Each is wanted twice: for the map, and
   *  by lib/gaps.ts, for where there is nothing on it. */
  private held = new Map<
    string,
    { answer: Promise<GetResourceResponse<unknown>>; stop: AbortController; readers: number }
  >();

  /**
   * @param background The address of the background map, if there is one.
   * @param keep Whether what is read of it stays on the device.
   * @param onLayer Called when the start of any other file has been read, for
   *   the first time or because the file was replaced.
   */
  constructor(
    private background: string | null = null,
    private keep = false,
    private onLayer: (replaced: boolean) => void = () => {},
  ) {}

  private open(url: string): PMTiles {
    const known = this.protocol.get(url);
    if (known) return known;
    const isBackground = url === this.background;
    const source = new PatientSource(url, WAITS_MS, (replaced) => {
      if (isBackground) return;
      if (replaced) this.held.clear();
      this.onLayer(replaced);
    });
    const file = new PMTiles(isBackground && this.keep ? new KeptSource(source) : source);
    this.protocol.add(file);
    return file;
  }

  /** For `maplibregl.addProtocol("pmtiles", …)`. */
  load: AddProtocolAction = async (params, abort) => {
    const url = FILE.exec(params.url)?.[1];
    const isBackground = Boolean(url) && url === this.background;
    if (url) this.open(url);
    if (params.type === "image") return this.share(params, abort);
    const answer = await this.protocol.tile(params, abort);
    if (!isBackground) return answer;

    // The background is cut at the border, and the wider a tile the further it
    // reaches over it. In a layer of data a missing tile says that there is
    // nothing there. Here it says that there is a coarser one, and an error is
    // what makes MapLibre go and look for it. So it may not be told where the
    // file ends either, or it would not ask.
    if (params.type === "json") {
      const { bounds: _, ...rest } = answer.data as Record<string, unknown>;
      return { ...answer, data: rest };
    }
    if (!(answer.data as Uint8Array).byteLength) throw new Error(PAST_THE_EDGE);
    return answer;
  };

  /** One read for all who want the same picture. It is given up when the last
   *  of them has gone. */
  private async share(...[params, abort]: Parameters<AddProtocolAction>) {
    abort.signal.throwIfAborted();
    const { url } = params;
    let read = this.held.get(url);
    if (!read) {
      const stop = new AbortController();
      read = { answer: this.protocol.tile(params, stop), stop, readers: 0 };
      this.held.set(url, read);
      if (this.held.size > HELD) this.held.delete(this.held.keys().next().value!);
    }
    const mine = read;
    const drop = () => {
      if (this.held.get(url) === mine) this.held.delete(url);
    };
    const leave = () => {
      if (--mine.readers > 0) return;
      mine.stop.abort();
      drop();
    };
    mine.readers++;
    abort.signal.addEventListener("abort", leave);
    try {
      return await mine.answer;
    } catch (e) {
      // The next one to ask is to have a new try.
      drop();
      throw e;
    } finally {
      abort.signal.removeEventListener("abort", leave);
    }
  }

  /**
   * What the map shows of a layer on one of its tiles. Closer than the file
   * goes, that is a part of its deepest one.
   */
  async drawnAt(url: string, z: number, x: number, y: number, abort: AbortController) {
    const { minZoom, maxZoom } = await this.open(url).getHeader();
    // When a tile is lost MapLibre asks for a coarser one, and in the end for
    // coarser ones than there are. That is not a tile with nothing on it.
    if (z < minZoom) throw new Error("the layer begins closer than this");
    const n = 2 ** Math.max(0, z - maxZoom);
    const tile = [Math.min(z, maxZoom), Math.floor(x / n), Math.floor(y / n)].join("/");
    const { data } = await this.share({ url: `pmtiles://${url}/${tile}`, type: "image" }, abort);
    return {
      data: data as Uint8Array<ArrayBuffer> | null | undefined,
      left: (x % n) / n,
      top: (y % n) / n,
      side: 1 / n,
    };
  }

  /**
   * Reads the tiles with the whole country on them, so that they are kept.
   * Someone who opened a link to one street, and later has no connection, then
   * has the country's rivers, roads and towns under whatever they look at.
   */
  async keepCountry() {
    if (!this.background || !this.keep) return;
    for (const tile of COUNTRY_TILES) {
      const url = `pmtiles://${this.background}/${tile}`;
      await this.load({ url, type: "arrayBuffer" }, new AbortController());
    }
  }

  /** Drops everything read so far, failures with it. */
  forget() {
    this.protocol.tiles.clear();
    this.held.clear();
  }
}
