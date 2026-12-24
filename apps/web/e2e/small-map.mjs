/**
 * A background map for the tests. No map file goes into Git, so this writes
 * one: a PMTiles archive of vector tiles, of about a kilobyte.
 *
 * It has the shape of the one that pipeline/basemap/cut_basemap.py cuts. From
 * afar it has everything, and close by only one square: past the edge of that
 * the map has to make do with a coarser tile. From afar all of it is sea, and
 * the square is all houses, so the colour on the screen says which tile it is.
 */
import { zxyToTileId } from "pmtiles";

/** The square, as a tile: Bo and what is around it. */
export const SQUARE = { z: 9, x: 239, y: 244 };
const DEEPEST = 14;

// --- vector tiles, which are Protocol Buffers ---------------------------------

/** @param {number} n @returns {number[]} */
const varint = (n) => (n > 127 ? [(n & 127) | 128, ...varint(n >>> 7)] : [n]);
/** @param {number} id @param {number[]} bytes */
const bytesField = (id, bytes) => [...varint((id << 3) | 2), ...varint(bytes.length), ...bytes];
/** @param {number} id @param {number} n */
const numberField = (id, n) => [...varint(id << 3), ...varint(n)];
/** @param {string} s */
const text = (s) => [...Buffer.from(s)];

/** A tile with one shape on it, which covers all of it.
 *  @param {string} layer @param {string} kind */
function covered(layer, kind) {
  // To 0,0; then three lines, right, down and left by 4096; then close.
  const outline = [9, 0, 0, 26, 8192, 0, 0, 8192, 8191, 0, 15].flatMap(varint);
  const shape = [...bytesField(2, [0, 0]), ...numberField(3, 3), ...bytesField(4, outline)];
  return bytesField(3, [
    ...bytesField(1, text(layer)),
    ...bytesField(2, shape),
    ...bytesField(3, text("kind")),
    ...bytesField(4, bytesField(1, text(kind))),
    ...numberField(5, 4096),
    ...numberField(15, 2),
  ]);
}

// --- the archive ----------------------------------------------------------------

/** How many tiles there are at all the zooms before this one. @param {number} z */
export const before = (z) => (4 ** z - 1) / 3;

/** Tiles are numbered along a curve, on which those inside one square follow
 *  each other at every zoom. This is where they are, at zoom `z`.
 *  @param {number} z */
export function inSquare(z) {
  const run = 4 ** (z - SQUARE.z);
  const place = zxyToTileId(SQUARE.z, SQUARE.x, SQUARE.y) - before(SQUARE.z);
  return { id: before(z) + place * run, run };
}

/** What is in a tile, as PMTiles numbers it. */
export const KIND = { vector: 1, png: 2 };

/**
 * A PMTiles file. Each entry is `run` tiles in a row from number `id`, all the
 * same, and the entries are in the order of their numbers.
 *
 * @param {{ id: number, run: number, tile: ArrayLike<number> }[]} entries
 * @param {{ kind: number, zooms: [number, number], about?: object }} what
 * @returns {Buffer}
 */
export function archive(entries, { kind, zooms, about: said = {} }) {
  let offset = 0;
  const offsets = entries.map(({ tile }) => (offset += tile.length) - tile.length);
  const index = [
    ...varint(entries.length),
    ...entries.flatMap(({ id }, i) => varint(id - (entries[i - 1]?.id ?? 0))),
    ...entries.flatMap(({ run }) => varint(run)),
    ...entries.flatMap(({ tile }) => varint(tile.length)),
    ...offsets.flatMap((from) => varint(from + 1)),
  ];
  const about = text(JSON.stringify(said));
  const tiles = entries.flatMap(({ tile }) => Array.from(tile));

  const header = Buffer.alloc(127);
  header.write("PMTiles", "latin1");
  header[7] = 3;
  const aboutFrom = header.length + index.length;
  const tilesFrom = aboutFrom + about.length;
  const numbers = [
    ...[header.length, index.length, aboutFrom, about.length],
    ...[tilesFrom, 0], // no second level to the index
    ...[tilesFrom, tiles.length],
    ...[entries.reduce((sum, { run }) => sum + run, 0), entries.length, entries.length],
  ];
  numbers.forEach((n, i) => header.writeBigUInt64LE(BigInt(n), 8 + i * 8));
  // In order; index and tiles not compressed; what the tiles are; the zooms.
  header.set([1, 1, 1, kind, ...zooms], 96);
  [-13.4, 6.85, -10.25, 10.05].forEach((v, i) => header.writeInt32LE(v * 1e7, 102 + i * 4));
  header[118] = 7;
  [-11.8, 8.45].forEach((v, i) => header.writeInt32LE(v * 1e7, 119 + i * 4));

  return Buffer.concat([header, Buffer.from([...index, ...about, ...tiles])]);
}

/** @param {{about?: string}} [edition] Any other text in it makes another file
 *  of it, with every tile in another place. @returns {Buffer} */
export function smallMap({ about: edition = "" } = {}) {
  const sea = covered("water", "ocean");
  const houses = covered("landuse", "residential");
  // One entry does for each zoom, and each has a copy of its own: a tile that
  // was read says nothing about the next.
  const entries = [];
  for (let z = 0; z <= DEEPEST; z++) {
    entries.push(
      z < SQUARE.z
        ? { id: before(z), run: 4 ** z, tile: sea }
        : { ...inSquare(z), tile: houses },
    );
  }
  return archive(entries, { kind: KIND.vector, zooms: [0, DEEPEST], about: { edition } });
}
