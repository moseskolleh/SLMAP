/**
 * Lines over the ground where a layer cannot say, such as where cloud hid it
 * all month.
 *
 * What a layer lets through where it has a value near the middle of its ramp
 * looks like the land itself, and a gap would be taken for a usual month. Nor
 * will a flat colour do: any grey is the same as some step of the ramp to a
 * reader who is colour-blind, or on a grey print. So the gaps have lines.
 *
 * They are drawn tile by tile, each once the layer's own tile has come, and
 * only where there is nothing on that. A tile that is on its way, or was lost,
 * says nothing about the ground, and nor does the map.
 */
import type { MultiPolygon } from "geojson";
import type { AddProtocolAction } from "maplibre-gl";

/** The pixels along a tile, which the map draws at 180 to 360 of its own. Not
 *  256 or 512: of a side that is a power of two the graphics card makes smaller
 *  copies as well, and halfway between two zooms some tiles were drawn from one
 *  copy and some from another, with the lines sharp on these and faint on those. */
const SIDE = 384;
/** How many lines cross the foot of a tile. It divides evenly, so they go on
 *  into the next one. */
const LINES = 24;
const WEIGHT = 2.4;

/** A closed line, in parts of the square that all web maps are cut from, and
 *  the box around it. */
interface Ring {
  points: [number, number][];
  left: number;
  top: number;
  right: number;
  bottom: number;
}

const onSquare = ([lng, lat]: number[]): [number, number] => [
  lng / 360 + 0.5,
  0.5 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / (2 * Math.PI),
];

export function ringsOf(country: MultiPolygon): Ring[] {
  return country.coordinates.flat().map((ring) => {
    const points = ring.map(onSquare);
    const [xs, ys] = [points.map((p) => p[0]), points.map((p) => p[1])];
    return {
      points,
      left: Math.min(...xs),
      top: Math.min(...ys),
      right: Math.max(...xs),
      bottom: Math.max(...ys),
    };
  });
}

/** Those that are on a tile, or around it. */
export function ringsAt(rings: Ring[], z: number, x: number, y: number): Ring[] {
  const n = 2 ** z;
  return rings.filter(
    (r) => r.left * n < x + 1 && r.right * n > x && r.top * n < y + 1 && r.bottom * n > y,
  );
}

/** What a layer has on one tile of the map. */
export interface Drawn {
  /** The picture, or nothing where the file has no tile. */
  data?: BufferSource | null;
  /** The part of the picture that is on this tile, where the map is closer than
   *  the layer goes: its corner and its side, in parts of the picture's own. */
  left: number;
  top: number;
  side: number;
}

const TILE = /\/(\d+)\/(\d+)\/(\d+)$/;

/**
 * For `maplibregl.addProtocol`. The address ends in the zoom, x and y.
 *
 * @param read What the layer has there. When this fails, so does the tile.
 */
export function gapTiles(
  country: MultiPolygon,
  colour: string,
  read: (z: number, x: number, y: number, abort: AbortController) => Promise<Drawn>,
): AddProtocolAction {
  const rings = ringsOf(country);
  return async ({ url }, abort) => {
    const [z, x, y] = TILE.exec(url)!.slice(1).map(Number);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = SIDE;
    const pen = canvas.getContext("2d")!;
    const here = ringsAt(rings, z, x, y);
    // Beyond the border there is nothing to ask about.
    if (here.length > 0) {
      const { data, left, top, side } = await read(z, x, y, abort);
      const picture = data && (await createImageBitmap(new Blob([data])));
      pen.save();
      pen.beginPath();
      for (const { points } of here) {
        for (const [i, [px, py]] of points.entries()) {
          pen[i === 0 ? "moveTo" : "lineTo"]((px * 2 ** z - x) * SIDE, (py * 2 ** z - y) * SIDE);
        }
        pen.closePath();
      }
      pen.clip("evenodd");
      pen.beginPath();
      for (let i = 0; i <= 2 * LINES; i++) {
        const foot = ((i - LINES) * SIDE) / LINES;
        // From a little below the tile to a little above it.
        pen.moveTo(foot - WEIGHT, SIDE + WEIGHT);
        pen.lineTo(foot + SIDE + WEIGHT, -WEIGHT);
      }
      pen.strokeStyle = colour;
      pen.lineWidth = WEIGHT;
      pen.stroke();
      pen.restore();
      if (picture) {
        const { width, height } = picture;
        pen.globalCompositeOperation = "destination-out";
        pen.imageSmoothingEnabled = false;
        pen.drawImage(
          picture,
          left * width, top * height, side * width, side * height,
          0, 0, SIDE, SIDE,
        );
        picture.close();
      }
    }
    return { data: await createImageBitmap(canvas) };
  };
}
