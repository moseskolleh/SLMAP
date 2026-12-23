#!/usr/bin/env python3
"""Build the gazetteer: the places the map's search box knows. ROADMAP 2.5.

Stdlib only, so this runs before you install anything.

    python3 pipeline/places/build_gazetteer.py
    python3 pipeline/places/build_gazetteer.py --osm-zip places.zip --codab-zip codab.zip

Writes two files, because they carry two licences:

    data/places-osm.json        towns, villages and hamlets. OpenStreetMap, ODbL.
    data/places-freetown.json   Freetown neighbourhoods. Mostly OCHA COD-AB, CC BY-IGO.

They are joined in the reader's browser and nowhere else. OpenStreetMap's
licence is share-alike: merging the two into one file would put the whole of it
under ODbL, and LICENSE-DATA says not to.

What this replaced
------------------
A list of 27 places typed in by hand, which said of itself that it was "NOT a
data source". Two districts, Falaba and Karene, had no entry at all, and several
of the positions were wrong by more than a phone screen: Lungi by 3.9 km, Lumley
by 2.3 km, Wellington by 2.2 km, Congo Town and Goderich by 2 km.

Where each place comes from
---------------------------
**Everything outside Freetown** is an OpenStreetMap settlement with a name, from
the Humanitarian OpenStreetMap Team's monthly export. Isolated dwellings are
left out: they are somebody's house.

**Freetown's neighbourhoods** are not in that export, which has no suburbs. COD-AB
level 4 divides the city into sections, and SECTIONS names the ones people use as
place names. The position is a point inside the section, computed here. Three
well-known places are not sections, and POINTS takes them from the US National
Geospatial-Intelligence Agency's names server, with the city itself: the mapped
point for Freetown is in Pipeline, 4 km west of the centre. One, Culvert, is in
neither source; its position is still the hand-entered one and it is marked
approximate, so the map can say so.

**The district** is always worked out here, from the position and the committed
district boundaries. Never from the export's own columns: they use whatever
boundary file the exporter had, and the p-code has to be ours.
"""
import argparse
import hashlib
import io
import json
import re
import sys
import unicodedata
import urllib.error
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config as C  # noqa: E402
from boundaries.fetch_admin import fetch_hdx, get  # noqa: E402
from places.geometry import Locator, distance_km, representative_point  # noqa: E402

DATA = C.DATA

OSM_URL = (
    "https://production-raw-data-api.s3.amazonaws.com/ISO3/SLE/populated_places/"
    "hotosm_sle_populated_places_osm_geojson.zip"
)
OSM_MEMBER = "populated_places.geojson"

#: What OpenStreetMap calls a settlement, largest first. The order decides which
#: of two entries for one place is kept.
KINDS = ("city", "town", "village", "hamlet")

#: Two entries with one name this close together are one place mapped twice.
SAME_PLACE_KM = 1.0
#: The same, between an OpenStreetMap entry and one of ours below. The city and
#: its sections are kilometres across, so the two points can be that far apart.
SAME_NEIGHBOURHOOD_KM = 5.0
#: A place mapped this far outside every district belongs to the nearest one:
#: the coast is drawn differently in every source. Further out, it is in Guinea,
#: in Liberia or in the sea.
OFFSHORE_KM = 1.0

#: Four decimals is 11 metres, well inside any settlement.
DECIMALS = 4

#: Fewer places than this is a truncated export, not a smaller country.
MIN_PLACES = 7000

# Freetown neighbourhoods that are sections in COD-AB level 4:
# id -> (name, section code, other names people use).
#
# The names are written out because COD-AB's are cut at 18 characters ("George
# Brook (Dwor") and capitalised by machine ("Susan' S Bay"). The code is the
# pre-December-2026 p-code, which the newer files keep in `adm4_srcid`.
SECTIONS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "aberdeen": ("Aberdeen", "SL04020801", ()),
    "ascension-town": ("Ascension Town", "SL04020601", ()),
    "bottom-oku": ("Bottom Oku", "SL04020503", ()),
    "brookfields": ("Brookfields", "SL04020602", ()),
    "cline-town": ("Cline Town", "SL04020301", ()),
    "cockerill": ("Cockerill", "SL04020802", ()),
    "cockle-bay": ("Cockle Bay", "SL04020803", ()),
    "congo-town": ("Congo Town", "SL04020703", ()),
    "congo-water": ("Congo Water", "SL04020504", ()),
    "dworzark": ("Dworzark", "SL04020704", ("George Brook", "Dwarzark")),
    "foulah-town": ("Foulah Town", "SL04020403", ("Fula Town",)),
    "fourah-bay": ("Fourah Bay", "SL04020302", ()),
    "ginger-hall": ("Ginger Hall", "SL04020404", ()),
    "goderich": ("Goderich", "SL04010403", ("Funkia",)),
    "hill-station": ("Hill Station", "SL04020804", ()),
    "jalloh-terrace": ("Jalloh Terrace", "SL04020508", ()),
    "juba": ("Juba", "SL04020805", ("Kaningo",)),
    "kingtom": ("Kingtom", "SL04020603", ()),
    "kissy-brook": ("Kissy Brook", "SL04020405", ()),
    "kossoh-town": ("Kossoh Town", "SL04020303", ()),
    "kroo-town": ("Kroo Town", "SL04020604", ()),
    "kuntolor": ("Kuntolor", "SL04020514", ()),
    "lumley": ("Lumley", "SL04020806", ()),
    "magazine": ("Magazine", "SL04020406", ()),
    "malama": ("Malama", "SL04020807", ()),
    "mamba-ridge": ("Mamba Ridge", "SL04020516", ()),
    "mount-aureol": ("Mount Aureol", "SL04020407", ()),
    "murray-town": ("Murray Town", "SL04020808", ()),
    "new-england": ("New England", "SL04020705", ()),
    "pipeline": ("Pipeline", "SL04020809", ()),
    "portee": ("Portee", "SL04020521", ()),
    "robis": ("Robis", "SL04020522", ()),
    "sorie-town": ("Sorie Town", "SL04020103", ()),
    "susans-bay": ("Susan's Bay", "SL04020104", ()),
    "tengbeh-town": ("Tengbeh Town", "SL04020707", ()),
    "thunder-hill": ("Thunder Hill", "SL04020526", ()),
    "tower-hill": ("Tower Hill", "SL04020105", ()),
    "wilberforce": ("Wilberforce", "SL04020810", ()),
}

NGA = "NGA GEOnet Names Server, via HDX sierra-leone-settlements"

# The city, and neighbourhoods that are not a section of their own:
# id -> (name, kind, longitude, latitude, source, or None where there is none).
POINTS: dict[str, tuple[str, str, float, float, str | None]] = {
    "freetown": ("Freetown", "city", -13.2342, 8.4900, NGA),
    "kroo-bay": ("Kroo Bay", "neighbourhood", -13.2417, 8.4878, NGA),
    "kissy": ("Kissy", "neighbourhood", -13.1931, 8.4686, NGA),
    "wellington": ("Wellington", "neighbourhood", -13.1694, 8.4486, NGA),
    # Hand-entered before this script existed, and in neither source. It floods,
    # so it stays searchable; the map says its position is approximate.
    "culvert": ("Culvert", "neighbourhood", -13.190, 8.463, None),
}

# Ids that links already in circulation use, for places whose OpenStreetMap name
# would not produce them. Keyed by the OpenStreetMap object.
KEEP_ID = {
    "node/3072025742": "lungi",  # mapped as "Lungi-Town"
    "node/384359233": "regent",  # a village, and villages are not given a word id
    "way/43317204": "bumbuna",  # mapped as "Bumbuna Town"
}

# Every id a shared link has ever been able to carry. A build that drops one
# would send those links to the default view, so it is refused.
REQUIRED_IDS = frozenset((
    "kroo-bay", "susans-bay", "dworzark", "culvert", "lumley", "regent", "congo-town",
    "aberdeen", "kissy", "wellington", "goderich", "hastings", "waterloo", "freetown",
    "bo", "kenema", "makeni", "koidu", "port-loko", "bonthe", "kabala", "kailahun",
    "moyamba", "pujehun", "magburaka", "lungi", "kambia",
))

ODBL = "https://opendatacommons.org/licenses/odbl/1-0/"
CC_BY_IGO = "https://creativecommons.org/licenses/by/3.0/igo/"


# --- names ------------------------------------------------------------------


def key(name: str) -> str:
    """A name with everything that varies between spellings of it removed:
    case, accents, spaces, hyphens and apostrophes."""
    plain = unicodedata.normalize("NFKD", name)
    return re.sub(r"[^a-z0-9]", "", plain.encode("ascii", "ignore").decode().lower())


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain.replace("'", "")).strip("-")


def clean(name: str | None) -> str | None:
    """The name as it will be shown, or None if this is not one: no letters in
    it, or a settlement the mapper says is no longer there."""
    name = " ".join((name or "").split())
    if not re.search(r"[^\W\d_]", name) or "abandoned" in name.lower():
        return None
    return name


# --- reading ----------------------------------------------------------------


def read_osm(blob: bytes) -> tuple[list[dict], str]:
    """The export's features, and the date of the OpenStreetMap it was cut from."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            gj = json.loads(z.read(OSM_MEMBER))
            snapshot = json.loads(z.read("metadata.json"))["properties"]["oex:snapshot"]
    except (zipfile.BadZipFile, KeyError) as e:
        raise RuntimeError(f"the export is not laid out as expected: {e!r}") from e
    if not isinstance(gj.get("features"), list):
        raise RuntimeError(f"{OSM_MEMBER} is not a GeoJSON FeatureCollection")
    return gj["features"], snapshot


def read_sections(blob: bytes) -> dict[str, dict]:
    """COD-AB level 4 geometry, by section code."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            features = json.loads(z.read("sle_admin4.geojson"))["features"]
    except (zipfile.BadZipFile, KeyError) as e:
        raise RuntimeError(f"the boundary bundle has no level 4: {e!r}") from e
    out = {}
    for f in features:
        p = f["properties"]
        code = p.get("adm4_srcid") or p.get("adm4_pcode")
        if code:
            out[code] = f["geometry"]
    return out


# --- building ---------------------------------------------------------------


def neighbourhoods(sections: dict[str, dict], locate) -> list[dict]:
    """The city and its neighbourhoods, by id."""
    out = []
    for pid, (name, code, also) in SECTIONS.items():
        if code not in sections:
            raise RuntimeError(f"COD-AB level 4 has no section {code} for {name}")
        lng, lat = representative_point(sections[code])
        out.append(
            {"id": pid, "name": name, "kind": "neighbourhood",
             "lng": round(lng, DECIMALS), "lat": round(lat, DECIMALS),
             "also": list(also), "source": f"COD-AB level 4, {code}"}
        )
    for pid, (name, kind, lng, lat, source) in POINTS.items():
        place = {"id": pid, "name": name, "kind": kind, "lng": lng, "lat": lat, "also": [],
                 "source": source or "entered by hand"}
        if source is None:
            place["approximate"] = True
        out.append(place)
    for p in out:
        p["district"] = locate((p["lng"], p["lat"]))
    return sorted(out, key=lambda p: p["id"])


def settlements(features: list[dict], locate, ours: list[dict]) -> tuple[list[dict], dict]:
    """The OpenStreetMap places, one entry each, with what was left out and why."""
    dropped = {"no usable name": 0, "outside every district": 0, "mapped twice": 0,
               "in the Freetown file": 0}
    found = []
    for f in features:
        p = f["properties"]
        if p.get("place") not in KINDS:
            continue
        name = clean(p.get("name"))
        if name is None:
            dropped["no usable name"] += 1
            continue
        geom = f["geometry"]
        at = geom["coordinates"] if geom["type"] == "Point" else representative_point(geom)
        lng, lat = round(at[0], DECIMALS), round(at[1], DECIMALS)
        district = locate((lng, lat))
        if district is None:
            dropped["outside every district"] += 1
            continue
        found.append({"osm": p["id"], "name": name, "kind": p["place"], "district": district,
                      "lng": lng, "lat": lat, "also": also_known_as(name, p.get("name_en"))})

    # Largest kind first, then the object's own number, so that which of two
    # entries survives does not depend on the order of the export.
    found.sort(key=lambda p: (KINDS.index(p["kind"]), osm_number(p["osm"])))
    kept: dict[str, list[dict]] = {}
    for p in ours:
        for name in (p["name"], *p["also"]):
            kept.setdefault(key(name), []).append(p)
    out = []
    for p in found:
        near = [q for q in kept.get(key(p["name"]), ())
                if distance_km((p["lng"], p["lat"]), (q["lng"], q["lat"]))
                <= (SAME_PLACE_KM if "osm" in q else SAME_NEIGHBOURHOOD_KM)]
        if near:
            reason = "mapped twice" if "osm" in near[0] else "in the Freetown file"
            dropped[reason] += 1
            continue
        kept.setdefault(key(p["name"]), []).append(p)
        out.append(p)

    for p in out:
        if p["kind"] != "city" and in_freetown(p):
            p["kind"] = "neighbourhood"
        elif p["kind"] == "town" and (plain := re.sub(r"[ -]+Town$", "", p["name"])) != p["name"]:
            # Mapped as "Lungi-Town" and "Bumbuna Town", and called Lungi and
            # Bumbuna. In Freetown the word is part of the name: Allen Town.
            p["also"].insert(0, p["name"])
            p["name"] = plain
    give_ids(out, taken={p["id"] for p in ours})
    out.sort(key=lambda p: (key(p["name"]), osm_number(p["osm"])))
    return out, dropped


def in_freetown(p: dict) -> bool:
    """Whether a place is part of the city. Mappers tag several Freetown
    neighbourhoods as towns or villages because "Town" is in their names. The
    box is needed as well as the district: Western Area Urban also has Tasso
    Island, 15 km out in the river."""
    west, south, east, north = C.FREETOWN_BBOX
    return p["district"] == "SL0402" and west <= p["lng"] <= east and south <= p["lat"] <= north


def also_known_as(name: str, name_en: str | None) -> list[str]:
    other = clean(name_en)
    return [other] if other and key(other) != key(name) else []


def osm_number(ref: str) -> tuple[int, str]:
    kind, _, number = ref.partition("/")
    return int(number), kind


def give_ids(places: list[dict], taken: set[str]) -> None:
    """A word for cities and towns, which is what a shared link should read as,
    and the OpenStreetMap object for everything smaller: there are sixteen
    Nyandehuns in Moyamba District alone."""
    taken = set(taken) | set(KEEP_ID.values())
    for p in places:
        kind, _, number = p["osm"].partition("/")
        ref = kind[0] + number
        if p["osm"] in KEEP_ID:
            p["id"] = KEEP_ID[p["osm"]]
        elif p["kind"] in ("city", "town"):
            word = slug(p["name"])
            p["id"] = word if word not in taken else f"{word}-{ref}"
            taken.add(p["id"])
        else:
            p["id"] = ref


# --- checking ---------------------------------------------------------------


def validate(osm: list[dict], freetown: list[dict], districts: dict[str, str]) -> list[str]:
    """Everything that must hold before these files can replace the ones there."""
    problems = []
    if len(osm) < MIN_PLACES:
        problems.append(f"only {len(osm)} places in the export; expected at least {MIN_PLACES}")

    ids = [p["id"] for p in osm + freetown]
    dupes = sorted({i for i in ids if ids.count(i) > 1}) if len(set(ids)) != len(ids) else []
    if dupes:
        problems.append(f"ids used twice: {dupes[:5]}")
    lost = sorted(REQUIRED_IDS - set(ids))
    if lost:
        problems.append(f"shared links use these ids and they are gone: {lost}")

    centres = {p["district"] for p in osm + freetown if p["kind"] in ("city", "town")}
    empty = sorted(name for code, name in districts.items() if code not in centres)
    if empty:
        problems.append(f"no city or town in {empty}")

    adrift = sorted(p["name"] for p in freetown if p["district"] is None)
    if adrift:
        problems.append(f"Freetown places outside every district: {adrift}")
    return problems


# --- writing ----------------------------------------------------------------


def dump(header: dict, columns: list[str], rows: list[list]) -> str:
    """JSON with one place to a line, so a refresh can be read as a diff."""
    head = json.dumps({**header, "columns": columns}, indent=2, ensure_ascii=False)
    lines = ",\n".join(
        "    " + json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows
    )
    return f'{head[:-2]},\n  "places": [\n{lines}\n  ]\n}}\n'


def osm_file(places: list[dict], source: dict) -> str:
    header = {
        "title": "Settlements of Sierra Leone",
        "source": "OpenStreetMap, from the Humanitarian OpenStreetMap Team export on HDX",
        **source,
        "licence": "ODbL-1.0",
        "licence_url": ODBL,
        "attribution": "© OpenStreetMap contributors",
        "changes": (
            "Named cities, towns, villages and hamlets only. One entry where a place was "
            "mapped twice. The district is worked out from the position and the OCHA COD-AB "
            "district boundaries in data/sle-adm2.geojson. Places inside Freetown are given "
            "the kind 'neighbourhood'."
        ),
    }
    rows = []
    for p in places:
        ref = p["osm"][0] + p["osm"].partition("/")[2]
        row = [ref, p["name"], p["kind"], p["district"], p["lng"], p["lat"]]
        # The last two only where they say something: for nine places in ten the
        # id is the reference in the first column.
        if p["id"] != ref or p["also"]:
            row.append(p["id"])
        if p["also"]:
            row.append(p["also"])
        rows.append(row)
    return dump(header, ["osm", "name", "kind", "district", "lng", "lat", "id", "also"], rows)


def freetown_file(places: list[dict], source: dict) -> str:
    header = {
        "title": "Freetown and its neighbourhoods",
        "source": "OCHA COD-AB level 4, except where a place names another source",
        **source,
        "licence": "CC BY-IGO",
        "licence_url": CC_BY_IGO,
        "attribution": "OCHA COD-AB; Government of Sierra Leone",
        "changes": (
            "The position is a point inside the section, not the centre of the settlement. "
            "Names are written out where the source cuts them short."
        ),
    }
    return dump(
        header,
        ["id", "name", "kind", "district", "lng", "lat", "also", "source", "approximate"],
        [
            [p["id"], p["name"], p["kind"], p["district"], p["lng"], p["lat"], p["also"],
             p["source"], *([True] if p.get("approximate") else [])]
            for p in places
        ],
    )


def districts_on_disk() -> list[dict]:
    return json.loads((DATA / "sle-adm2.geojson").read_text())["features"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--osm-zip", type=Path, metavar="ZIP",
                    help="read a downloaded export instead of fetching it")
    ap.add_argument("--codab-zip", type=Path, metavar="ZIP",
                    help="read a downloaded COD-AB *.geojson.zip instead of fetching it")
    a = ap.parse_args()

    print("Building the gazetteer")
    try:
        osm_blob = a.osm_zip.read_bytes() if a.osm_zip else get(OSM_URL)
        features, snapshot = read_osm(osm_blob)
        if a.codab_zip:
            codab_blob, codab_url = a.codab_zip.read_bytes(), None
        else:
            codab_blob, meta = fetch_hdx()
            codab_url = meta["resource_url"]
        units = districts_on_disk()
        locator = Locator(units)

        def locate(p):
            return locator.find(p) or locator.nearest(p, OFFSHORE_KM)

        freetown = neighbourhoods(read_sections(codab_blob), locate)
        osm, dropped = settlements(features, locate, freetown)
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError, ValueError) as e:
        print(f"\nFAILED: {e}", file=sys.stderr)
        return 1

    names = {f["properties"]["pcode"]: f["properties"]["name"] for f in units}
    problems = validate(osm, freetown, names)
    if problems:
        print("\nGAZETTEER REJECTED — nothing written:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 2

    for reason, n in dropped.items():
        print(f"  left out, {reason}: {n}")
    files = {
        "places-osm.json": osm_file(osm, {
            "url": OSM_URL, "sha256": hashlib.sha256(osm_blob).hexdigest(), "snapshot": snapshot,
        }),
        "places-freetown.json": freetown_file(freetown, {
            "url": codab_url or "https://data.humdata.org/dataset/cod-ab-sle",
            "sha256": hashlib.sha256(codab_blob).hexdigest(),
        }),
    }
    for name, text in files.items():
        (DATA / name).write_text(text, encoding="utf-8")
        print(f"  wrote {name}  ({len(text.encode()) / 1e3:.0f} KB)")
    kinds = {k: sum(p["kind"] == k for p in osm) for k in (*KINDS, "neighbourhood")}
    print(f"  {len(osm)} OpenStreetMap places {kinds}, {len(freetown)} Freetown entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
