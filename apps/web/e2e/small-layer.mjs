/**
 * A layer of data for the tests, made as they make their background map: see
 * small-map.mjs. It is a PMTiles file of PNG tiles, of a few kilobytes.
 *
 * It has the shape of the ones that pipeline/rastertiles.py makes: 256 pixels
 * to a tile, from zoom 6, and a tile everywhere, with nothing to see on it
 * where the layer has no value. From afar all of it has the first of two
 * colours. Close by, the square around Bo has the second, if there is one, and
 * the rest of the country has none.
 */
import { crc32, deflateSync } from "node:zlib";

import { archive, before, inSquare, KIND, SQUARE } from "./small-map.mjs";

const SIDE = 256;
const [FIRST, DEEPEST] = [6, 10];

/** One part of a PNG. @param {string} name @param {Buffer} body */
function chunk(name, body) {
  const named = Buffer.concat([Buffer.from(name, "latin1"), body]);
  const [length, sum] = [Buffer.alloc(4), Buffer.alloc(4)];
  length.writeUInt32BE(body.length);
  sum.writeUInt32BE(crc32(named));
  return Buffer.concat([length, named, sum]);
}

/** A tile of one colour, "#rrggbb", or with nothing on it. @param {string} [colour] */
function plain(colour) {
  const pixel = colour ? [...Buffer.from(colour.slice(1), "hex"), 255] : [0, 0, 0, 0];
  // Each row begins with how it was packed: not at all.
  const row = Buffer.from([0, ...Array(SIDE).fill(pixel).flat()]);
  const head = Buffer.alloc(13);
  head.writeUInt32BE(SIDE, 0);
  head.writeUInt32BE(SIDE, 4);
  head.set([8, 6], 8); // eight bits each of red, green, blue and opacity
  return Buffer.concat([
    Buffer.from("\x89PNG\r\n\x1a\n", "latin1"),
    chunk("IHDR", head),
    chunk("IDAT", deflateSync(Buffer.concat(Array(SIDE).fill(row)))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

/** @param {string} afar @param {string} [close] @returns {Buffer} */
export function smallLayer(afar, close) {
  const [everywhere, square, nothing] = [plain(afar), plain(close), plain()];
  const entries = [];
  for (let z = FIRST; z <= DEEPEST; z++) {
    if (z < SQUARE.z) {
      entries.push({ id: before(z), run: 4 ** z, tile: everywhere });
      continue;
    }
    const { id, run } = inSquare(z);
    entries.push(
      { id: before(z), run: id - before(z), tile: nothing },
      { id, run, tile: square },
      { id: id + run, run: before(z + 1) - id - run, tile: nothing },
    );
  }
  return archive(entries, { kind: KIND.png, zooms: [FIRST, DEEPEST] });
}
