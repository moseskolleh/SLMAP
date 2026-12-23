/**
 * The satellite pictures behind the "Satellite" and "Hybrid" views.
 *
 * EOxCloudless: a year of Sentinel-2, with the clouds taken out. Neither a
 * single day nor today, and 10 metres to the dot, which shows a road, a
 * river and the edge of a town, and not a house.
 *
 * It is the one thing on the map that is not served with the site. Its terms
 * (https://cloudless.eox.at/license-non-commercial, read December 2026) let a
 * site use the tile service directly when it earns nothing and shows the
 * credit, in these words. They do not cover commercial use, and so:
 *
 *  - the map in somebody else's page never shows it. A newspaper is a business
 *    and its page is not ours to vouch for. See Explorer.
 *  - nothing here is fetched ahead or in bulk. The service is shared and slows
 *    down whoever does that.
 *
 * To move to a later year, change YEAR when the service has it. Each year has
 * a credit of its own.
 */
const YEAR = 2025;

export const IMAGERY_YEAR = YEAR;
export const IMAGERY_TILES =
  `https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-${YEAR}_3857/default/g/{z}/{y}/{x}.jpg`;
/** The last zoom with anything in it. The service answers beyond this too, with
 *  the same dots drawn larger, which the browser can do without asking. */
export const IMAGERY_MAXZOOM = 14;

export const IMAGERY_HOME = "https://cloudless.eox.at";
export const IMAGERY_LICENCE = "https://creativecommons.org/licenses/by-nc-sa/4.0/";
/** Word for word what EOX asks for, with its link made one. */
export const IMAGERY_CREDIT =
  `EOxCloudless <a href="${IMAGERY_HOME}" target="_blank" rel="noopener">${IMAGERY_HOME}</a> ` +
  `by EOX IT Services GmbH (Contains modified Copernicus Sentinel data ${YEAR})`;
