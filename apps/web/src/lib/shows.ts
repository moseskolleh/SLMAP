/**
 * What the layers show, in a sentence about all of them. The pages that say what
 * this map is take it from here, so that they name no layer that is not on it
 * yet, and leave out none that is.
 */
import type { Layer } from "./manifest";

/** For the middle of a sentence that begins with "It shows". */
const SHOWS: Record<string, string> = {
  "water-seen": "where satellites have seen water",
  "water-in-rains": "in how many rainy seasons radar saw the ground under water",
  "terrain-susceptibility": "which ground lies low beside a stream",
  "vegetation-anomaly": "how green the land is against earlier years",
  "flood-frequency": "how often a flood has been seen",
  "population-exposure": "who lives in the flood zone",
};

/** "A, B and C", or nothing when there are no layers. */
export const whatTheyShow = (layers: Layer[]): string =>
  new Intl.ListFormat("en-GB").format(layers.map((l) => SHOWS[l.id]).filter(Boolean));
