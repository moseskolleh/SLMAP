/**
 * Gazetteer SEED — deliberately small and deliberately temporary.
 *
 * These coordinates are approximate, hand-entered, and good enough to make
 * search work on day one. They are NOT a data source. Replace this file with a
 * proper gazetteer built from OSM + geoBoundaries in the pipeline
 * (`pipeline/boundaries/`) before launch, and delete it.
 *
 * The Freetown entries are here because they are the places that flood every
 * August and the places a journalist will search for first.
 */
export interface Place {
  id: string;
  name: string;
  kind: "settlement" | "city" | "district" | "neighbourhood";
  district: string;
  lng: number;
  lat: number;
  zoom: number;
}

export const PLACES: Place[] = [
  // --- Freetown / Western Area Urban --------------------------------------
  { id: "kroo-bay",   name: "Kroo Bay",    kind: "neighbourhood", district: "Western Area Urban", lng: -13.239, lat: 8.487, zoom: 15 },
  { id: "susans-bay", name: "Susan's Bay", kind: "neighbourhood", district: "Western Area Urban", lng: -13.229, lat: 8.492, zoom: 15 },
  { id: "dworzark",   name: "Dworzark",    kind: "neighbourhood", district: "Western Area Urban", lng: -13.245, lat: 8.470, zoom: 15 },
  { id: "culvert",    name: "Culvert",     kind: "neighbourhood", district: "Western Area Urban", lng: -13.190, lat: 8.463, zoom: 15 },
  { id: "lumley",     name: "Lumley",      kind: "neighbourhood", district: "Western Area Urban", lng: -13.281, lat: 8.443, zoom: 14 },
  { id: "regent",     name: "Regent",      kind: "neighbourhood", district: "Western Area Rural", lng: -13.212, lat: 8.428, zoom: 14 },
  { id: "congo-town", name: "Congo Town",  kind: "neighbourhood", district: "Western Area Urban", lng: -13.256, lat: 8.463, zoom: 15 },
  { id: "aberdeen",   name: "Aberdeen",    kind: "neighbourhood", district: "Western Area Urban", lng: -13.283, lat: 8.485, zoom: 14 },
  { id: "kissy",      name: "Kissy",       kind: "neighbourhood", district: "Western Area Urban", lng: -13.185, lat: 8.470, zoom: 14 },
  { id: "wellington", name: "Wellington",  kind: "neighbourhood", district: "Western Area Urban", lng: -13.155, lat: 8.462, zoom: 14 },
  { id: "goderich",   name: "Goderich",    kind: "neighbourhood", district: "Western Area Rural", lng: -13.283, lat: 8.418, zoom: 14 },
  { id: "hastings",   name: "Hastings",    kind: "settlement",    district: "Western Area Rural", lng: -13.132, lat: 8.383, zoom: 13 },
  { id: "waterloo",   name: "Waterloo",    kind: "settlement",    district: "Western Area Rural", lng: -13.070, lat: 8.336, zoom: 13 },
  { id: "freetown",   name: "Freetown",    kind: "city",          district: "Western Area Urban", lng: -13.234, lat: 8.478, zoom: 12 },

  // --- Provincial centres --------------------------------------------------
  { id: "bo",         name: "Bo",          kind: "city", district: "Bo",          lng: -11.738, lat: 7.965, zoom: 13 },
  { id: "kenema",     name: "Kenema",      kind: "city", district: "Kenema",      lng: -11.188, lat: 7.877, zoom: 13 },
  { id: "makeni",     name: "Makeni",      kind: "city", district: "Bombali",     lng: -12.050, lat: 8.883, zoom: 13 },
  { id: "koidu",      name: "Koidu",       kind: "city", district: "Kono",        lng: -10.971, lat: 8.644, zoom: 13 },
  { id: "port-loko",  name: "Port Loko",   kind: "city", district: "Port Loko",   lng: -12.783, lat: 8.767, zoom: 13 },
  { id: "bonthe",     name: "Bonthe",      kind: "city", district: "Bonthe",      lng: -12.505, lat: 7.526, zoom: 13 },
  { id: "kabala",     name: "Kabala",      kind: "city", district: "Koinadugu",   lng: -11.553, lat: 9.588, zoom: 13 },
  { id: "kailahun",   name: "Kailahun",    kind: "city", district: "Kailahun",    lng: -10.567, lat: 8.283, zoom: 13 },
  { id: "moyamba",    name: "Moyamba",     kind: "city", district: "Moyamba",     lng: -12.436, lat: 8.159, zoom: 13 },
  { id: "pujehun",    name: "Pujehun",     kind: "city", district: "Pujehun",     lng: -11.721, lat: 7.358, zoom: 13 },
  { id: "magburaka",  name: "Magburaka",   kind: "city", district: "Tonkolili",   lng: -11.947, lat: 8.719, zoom: 13 },
  { id: "lungi",      name: "Lungi",       kind: "settlement", district: "Port Loko", lng: -13.200, lat: 8.617, zoom: 13 },
  { id: "kambia",     name: "Kambia",      kind: "city", district: "Kambia",      lng: -12.918, lat: 9.126, zoom: 13 },
];

export function searchPlaces(q: string, limit = 8): Place[] {
  const n = q.trim().toLowerCase();
  if (!n) return [];
  const scored = PLACES.map((p) => {
    const name = p.name.toLowerCase();
    let score = -1;
    if (name === n) score = 0;
    else if (name.startsWith(n)) score = 1;
    else if (name.includes(n)) score = 2;
    else if (p.district.toLowerCase().includes(n)) score = 3;
    return { p, score };
  })
    .filter((s) => s.score >= 0)
    .sort((a, b) => a.score - b.score || a.p.name.localeCompare(b.p.name));
  return scored.slice(0, limit).map((s) => s.p);
}

export const getPlace = (id: string) => PLACES.find((p) => p.id === id);
