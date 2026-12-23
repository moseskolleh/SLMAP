/**
 * Reads map tiles out of PMTiles files, over a connection that drops.
 *
 * pmtiles remembers the answer to every read of a file's index, and a failure
 * counts as an answer. One request lost in a tunnel, and that part of the map
 * stayed blank until the page was reloaded, whatever the network did next. So
 * a read that fails is tried again before anyone hears of it, and when the
 * reader asks to try again, everything remembered is forgotten.
 */
import type { AddProtocolAction } from "maplibre-gl";
import { FetchSource, PMTiles, Protocol, type RangeResponse } from "pmtiles";

/** How long to wait before the second try, and before the third. */
const WAITS_MS = [800, 2400];

/** A lost connection or a busy server passes. A 404 does not. */
const mayPass = (e: unknown) =>
  e instanceof TypeError || (e instanceof Error && /code: (429|5\d\d)$/.test(e.message));

export class PatientSource extends FetchSource {
  constructor(
    url: string,
    private waits: number[] = WAITS_MS,
  ) {
    super(url);
  }

  async getBytes(
    offset: number,
    length: number,
    signal?: AbortSignal,
    etag?: string,
  ): Promise<RangeResponse> {
    for (const wait of this.waits) {
      try {
        return await super.getBytes(offset, length, signal, etag);
      } catch (e) {
        // With no network at all, waiting only puts off saying so.
        if (signal?.aborted || !mayPass(e) || navigator.onLine === false) throw e;
        await new Promise((done) => setTimeout(done, wait));
        // The reader may have moved on while we waited.
        signal?.throwIfAborted();
      }
    }
    return super.getBytes(offset, length, signal, etag);
  }
}

const FILE = /^pmtiles:\/\/(.+?)(?:\/\d+\/\d+\/\d+)?$/;

export class Tiles {
  private protocol = new Protocol();

  /** For `maplibregl.addProtocol("pmtiles", …)`. */
  load: AddProtocolAction = (params, abort) => {
    const url = FILE.exec(params.url)?.[1];
    if (url && !this.protocol.get(url)) {
      this.protocol.add(new PMTiles(new PatientSource(url)));
    }
    return this.protocol.tile(params, abort);
  };

  /** Drops everything read so far, failures with it. */
  forget() {
    this.protocol.tiles.clear();
  }
}
