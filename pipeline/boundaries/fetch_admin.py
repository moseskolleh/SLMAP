#!/usr/bin/env python3
"""Fetch Sierra Leone administrative boundaries from OCHA COD-AB, via HDX.

Stdlib only, so this runs before you install anything.

    python3 pipeline/boundaries/fetch_admin.py --write-manifest
    python3 pipeline/boundaries/fetch_admin.py --from-file sle_admin_boundaries.geojson.zip

Writes data/sle-adm{1,2,3}.geojson and data/boundaries-provenance.json, which
records exactly which file they came from, down to its SHA-256.

Why COD-AB (ROADMAP 1.1)
------------------------
Sierra Leone reorganised in 2017: Falaba was split from Koinadugu, Karene from
Bombali, North West Province was created from part of Northern Province, and 41
chiefdoms that colonial administration had merged were restored, taking the
count from 149 to 190. geoBoundaries gbOpen SLE predates all of it.

This is the join key for every statistic this project will ever publish, and a
boundary error is silent: every polygon renders, every number computes, and the
map looks completely fine. OCHA's Common Operational Datasets are the reference
set for NDMA and the UN clusters, so the join to official data works by
construction, and every unit carries a **p-code** — the stable identifier
humanitarian and government data is keyed on. A name is not a key: "Western
Area Urban" is spelled at least four ways across published datasets, and
COD-AB itself spells Falaba "Fabala".

What COD-AB does and does not give us
-------------------------------------
COD-AB version 02 (reviewed 30 October 2025) has the 2017 provinces and
districts: 5 and 16. Its third level does NOT have the 190 chiefdoms. It has
167 units: the 149 pre-2017 chiefdoms, re-parented into the 2017 districts,
plus city councils and the Western Area's rural districts and urban wards.

So provinces and districts land, and per-district statistics may be
published on them. The chiefdom level is written — it is still the only
chiefdom geometry with p-codes and a correct parent district — but it lands
BLOCKED, with the reason in the manifest, and nothing may publish a
per-chiefdom number on it. The blocked state follows the count, not a flag: a
file with exactly 190 units at that level lands unblocked.

The p-codes are not allowed to change by accident
-------------------------------------------------
On 18 December 2026 HDX replaced the bundle in place with one that numbers
every unit differently (`SLE.002.004`, where this project and every table keyed
on COD-AB so far say `SL0206`). It passes every structural check: 5 provinces,
16 districts, unique codes, sound parents. Landing it would have broken every
shared link and every join, silently. So a file that drops a p-code already in
data/ is refused, whatever else is right about it, unless --accept-new-pcodes
says the change is meant. docs/methods/admin-boundaries.md has what is known
about that release and what adopting it would take.

Licence: CC BY-IGO, as published on HDX. Cite OCHA and the Government of Sierra
Leone; data/boundaries-provenance.json records both.
"""
import argparse
import hashlib
import io
import json
import re
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"

# Post-2017 Sierra Leone. These are the legal counts, not COD-AB's. A level
# whose file disagrees is the wrong vintage, whatever its source.
EXPECTED = {"ADM1": 5, "ADM2": 16, "ADM3": 190}
LEVELS = {"ADM1": "provinces", "ADM2": "districts", "ADM3": "chiefdoms"}

# Levels that must be the current structure or nothing at all is written.
# Provinces and districts are what per-district statistics join on.
REQUIRED = ("ADM1", "ADM2")

# A level that may land with the wrong count — written, but BLOCKED, with this
# reason in the manifest, so the app can draw it for orientation and nothing
# can publish a per-unit number on it. The reason is the decision recorded on
# 2026-11-25; the count is what triggers it. It describes one file, the one
# with KNOWN_BLOCKED_COUNT units; blocked_reason() has the wording for others.
MAY_LAND_BLOCKED = {
    "ADM3": (
        "Chiefdoms are not yet the current structure. Sierra Leone has 190 "
        "chiefdoms since the 2017 reorganisation; the authoritative boundary set "
        "(OCHA COD-AB) still carries the 149 pre-2017 chiefdoms, re-parented "
        "into the 2017 districts. Per-chiefdom statistics must not be published "
        "until a source with all 190 exists. See docs/methods/admin-boundaries.md."
    ),
}

# The unit count MAY_LAND_BLOCKED's reason was written about: COD-AB v02's 149
# pre-2017 chiefdoms and 18 city, rural-district and ward units. A file with
# any other count is not that file, and must not be described as if it were —
# the reason is shown to readers on the map.
KNOWN_BLOCKED_COUNT = {"ADM3": 167}

# Fewer units than this is a broken file, not an older vintage, and is refused
# rather than landed blocked. 149 is the pre-2017 chiefdom count: an empty
# archive member or an error object must never pass as "the old chiefdoms".
MIN_BLOCKED_COUNT = {"ADM3": 149}

# The 2017 reorganisation, as a presence check on names after correction.
# Counting alone would accept a file with the right number of wrong units.
MUST_CONTAIN = {
    "ADM1": ["North West"],
    "ADM2": ["Falaba", "Karene"],
}

# Spelling errors in the source, corrected for display and keyed by p-code so
# a correction can only ever touch the unit it was written for. The source
# spelling is kept on the feature as `source_name` and in the provenance file.
# When upstream fixes a spelling, its entry becomes a no-op and the fetcher
# says so — delete it then.
NAME_CORRECTIONS = {
    # COD-AB v02 spells Falaba District "Fabala". The district is Falaba.
    "SL0206": ("Fabala", "Falaba"),
}

# COD-AB ships 15 decimal places — nanometres. Six is ~0.1 m, finer than any
# survey behind these lines, and roughly halves the files. Neighbours share
# identical source vertices, so shared edges round identically and stay
# coincident.
COORD_DECIMALS = 6

HDX_PACKAGE = "https://data.humdata.org/api/3/action/package_show?id=cod-ab-sle"
ARCHIVE_SUFFIX = ".geojson.zip"
LICENCE = "CC BY-IGO"
ATTRIBUTION = "OCHA COD-AB; Government of Sierra Leone"

TIMEOUT = 180
UA = {"User-Agent": "slmap/0.1 (+https://github.com/moseskolleh/slmap)"}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def get_json(url: str) -> dict:
    return json.loads(get(url))


# --- source -----------------------------------------------------------------


def find_archive(package: dict) -> dict:
    """The GeoJSON bundle among the dataset's resources.

    HDX also publishes a geodatabase, a shapefile bundle and a spreadsheet of
    p-codes. GeoJSON is the only one the standard library can read, and it is
    the same data.
    """
    resources = package.get("resources", [])
    found = [r for r in resources if str(r.get("url", "")).endswith(ARCHIVE_SUFFIX)]
    if len(found) != 1:
        raise RuntimeError(
            f"expected exactly one *{ARCHIVE_SUFFIX} resource on HDX, found "
            f"{len(found)}: {[r.get('name') for r in resources]}. The dataset's "
            f"layout has changed; check {HDX_PACKAGE} by hand."
        )
    return found[0]


def fetch_hdx() -> tuple[bytes, dict]:
    package = get_json(HDX_PACKAGE)
    if not package.get("success"):
        raise RuntimeError(f"HDX refused the request: {package.get('error')}")
    package = package["result"]
    resource = find_archive(package)
    print(f"  {resource['name']}  (HDX, modified {resource.get('last_modified')})")
    blob = get(resource["url"])
    source = {
        "dataset": package.get("title"),
        "dataset_url": f"https://data.humdata.org/dataset/{package.get('name')}",
        "dataset_modified": package.get("metadata_modified"),
        "dataset_source": package.get("dataset_source"),
        "licence": package.get("license_title"),
        "resource": resource["name"],
        "resource_url": resource["url"],
        "resource_modified": resource.get("last_modified"),
    }
    return blob, source


def read_file(path: Path) -> tuple[bytes, dict]:
    """For a machine with no route to HDX: the same bundle, downloaded by hand.
    Validation is identical; provenance records that it came from a file."""
    print(f"  {path.name}  (local file)")
    return path.read_bytes(), {"resource": path.name, "resource_url": None}


def member_for(names: list[str], n: int) -> str:
    """`sle_admin2.geojson`, not `sle_admin2_em.geojson`.

    The `_em` files are the edge-matched variant, clipped to agree with
    neighbouring countries for cartography. OCHA is explicit that they do not
    replace the authoritative set, so they are never read.
    """
    pattern = re.compile(rf"(^|/)[a-z]{{3}}_admin{n}\.geojson$")
    hits = [m for m in names if pattern.search(m)]
    if len(hits) != 1:
        raise RuntimeError(
            f"expected one admin{n} GeoJSON in the archive, found {hits}; "
            f"members are {sorted(names)}"
        )
    return hits[0]


def read_archive(blob: bytes) -> dict[str, list[dict]]:
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as e:
        raise RuntimeError(f"the download is not a zip archive: {e}") from e
    names = z.namelist()
    raw: dict[str, list[dict]] = {}
    for level in LEVELS:
        member = member_for(names, int(level[-1]))
        gj = json.loads(z.read(member))
        if not isinstance(gj, dict) or not isinstance(gj.get("features"), list):
            raise RuntimeError(f"{member} is not a GeoJSON FeatureCollection")
        raw[level] = gj["features"]
    return raw


# --- normalisation ----------------------------------------------------------


def round_coords(coords, ndigits: int):
    """Round every position, then drop the consecutive duplicates rounding can
    create, so no ring gains a zero-length edge."""
    if coords and isinstance(coords[0], (int, float)):
        return [round(c, ndigits) for c in coords]
    if coords and isinstance(coords[0], list) and coords[0] and isinstance(
        coords[0][0], (int, float)
    ):
        out = []
        for p in coords:
            q = [round(c, ndigits) for c in p]
            if not out or q != out[-1]:
                out.append(q)
        return out
    return [round_coords(c, ndigits) for c in coords]


def round_geometry(geom: dict | None, ndigits: int = COORD_DECIMALS) -> dict | None:
    if geom is None:
        return None
    return {"type": geom["type"], "coordinates": round_coords(geom["coordinates"], ndigits)}


def _twice_area(ring: list, ndigits: int = COORD_DECIMALS) -> int:
    """Twice the ring's signed area, exactly, on the rounded integer grid."""
    s = 10**ndigits
    pts = [(round(p[0] * s), round(p[1] * s)) for p in ring]
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False))


def degenerate(geom: dict) -> bool:
    """True if rounding has collapsed any ring: fewer than four positions, not
    closed, a vertex repeated other than the closing one, or no area at all —
    or if there are no rings to begin with.

    A vertex rounded onto another edge of its own ring is NOT detected: that
    needs a segment test per vertex, too slow in pure Python for rings of tens
    of thousands of vertices. The landed files were checked for it once,
    externally, and had none.
    """
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    if not polys or any(not poly for poly in polys):
        return True
    return any(
        len(ring) < 4
        or ring[0] != ring[-1]
        or len({tuple(p) for p in ring[:-1]}) != len(ring) - 1
        or _twice_area(ring) == 0
        for poly in polys
        for ring in poly
    )


def _first(props: dict, *keys: str):
    for k in keys:
        if props.get(k):
            return props[k]
    return None


def normalise(feature: dict, level: str) -> dict:
    """Reduce COD-AB's property soup to the fields the rest of the project
    uses, and fail loudly if the p-code is not there.

    COD-AB ships a column per language and per level, most of them empty for
    Sierra Leone. They are dropped so that the p-code is the only key a
    consumer can find; keeping none of the p-codes would throw away the only
    stable key. Names are kept for display only — never join on
    them. Accepts the current HDX schema (adm2_pcode / adm2_name) and the
    older ones (ADM2_PCODE / ADM2_EN, admin2Pcode / admin2Name_en).
    """
    props = feature.get("properties") or {}
    n = int(level[-1])
    pcode = _first(props, f"adm{n}_pcode", f"ADM{n}_PCODE", f"admin{n}Pcode")
    name = _first(props, f"adm{n}_name", f"ADM{n}_EN", f"admin{n}Name_en")
    parent = None
    if n > 1:
        parent = _first(
            props, f"adm{n - 1}_pcode", f"ADM{n - 1}_PCODE", f"admin{n - 1}Pcode"
        )

    if not pcode or not name:
        raise RuntimeError(
            f"{level} feature has no p-code or name; got properties {sorted(props)}. "
            f"The upstream schema has changed — do not publish around this."
        )

    out = {"pcode": pcode, "name": name, "parent": parent, "level": level.lower()}
    wrong, right = NAME_CORRECTIONS.get(pcode, (None, None))
    if wrong is not None and name == wrong:
        out["name"] = right
        out["source_name"] = wrong

    return {
        "type": "Feature",
        "properties": out,
        "geometry": round_geometry(feature.get("geometry")),
    }


def build(raw: dict[str, list[dict]]) -> dict[str, dict]:
    collections = {}
    for level in LEVELS:
        features = [normalise(f, level) for f in raw[level]]
        collections[level] = {"type": "FeatureCollection", "features": features}
        n = len(features)
        flag = "" if n == EXPECTED[level] else f"  <-- EXPECTED {EXPECTED[level]}"
        print(f"  {level} ({LEVELS[level]}) {n} features{flag}")
    return collections


def corrections_applied(collections: dict[str, dict]) -> list[dict]:
    return [
        {"pcode": p["pcode"], "source": p["source_name"], "corrected": p["name"]}
        for c in collections.values()
        for p in (f["properties"] for f in c["features"])
        if "source_name" in p
    ]


def stale_corrections(collections: dict[str, dict]) -> list[str]:
    """Corrections whose p-code no longer carries the misspelling. Not an error
    — upstream fixing a name is good news — but the entry should go."""
    names = {
        f["properties"]["pcode"]: f["properties"].get("source_name", f["properties"]["name"])
        for c in collections.values()
        for f in c["features"]
    }
    return [
        f"{pcode}: source now says {names[pcode]!r}, not {wrong!r}"
        for pcode, (wrong, _) in NAME_CORRECTIONS.items()
        if pcode in names and names[pcode] != wrong
    ]


# --- validation -------------------------------------------------------------


def blocked_reason(level: str, count: int) -> str:
    """Why `level` lands blocked, true of a file with `count` units in it."""
    if count == KNOWN_BLOCKED_COUNT[level]:
        return MAY_LAND_BLOCKED[level]
    return (
        f"Sierra Leone has {EXPECTED[level]} {LEVELS[level]} since the 2017 "
        f"reorganisation; this boundary file (OCHA COD-AB) has {count} units at "
        f"this level, and they have not been checked against the official list. "
        f"Statistics per unit must not be published on them until they have. "
        f"See docs/methods/admin-boundaries.md."
    )


def validate(collections: dict[str, dict]) -> tuple[list[str], dict[str, str]]:
    """Everything that must hold before these files can be a join key.

    Returns (problems, blocked). Any problem means nothing is written. A
    blocked level is written, marked blocked, with its reason.
    """
    problems: list[str] = []
    blocked: dict[str, str] = {}

    for level, expected in EXPECTED.items():
        feats = collections[level]["features"]
        if len(feats) != expected:
            if level in MAY_LAND_BLOCKED and len(feats) >= MIN_BLOCKED_COUNT[level]:
                blocked[level] = blocked_reason(level, len(feats))
            else:
                problems.append(f"{level}: got {len(feats)} features, expected {expected}")

        names = [f["properties"]["name"] for f in feats]
        for required in MUST_CONTAIN.get(level, []):
            if not any(required.lower() in (n or "").lower() for n in names):
                problems.append(
                    f"{level}: no unit matching {required!r} — this file predates "
                    f"the 2017 reorganisation"
                )

        pcodes = [f["properties"]["pcode"] for f in feats]
        if any(p is None for p in pcodes):
            problems.append(f"{level}: some features have no p-code")
        elif len(set(pcodes)) != len(pcodes):
            dupes = sorted({p for p in pcodes if pcodes.count(p) > 1})
            problems.append(f"{level}: duplicate p-codes {dupes}")

        if any(f["geometry"] is None for f in feats):
            problems.append(f"{level}: some features have no geometry")
        else:
            thin = sorted(f["properties"]["pcode"] for f in feats if degenerate(f["geometry"]))
            if thin:
                problems.append(
                    f"{level}: rings collapsed by rounding to {COORD_DECIMALS} decimals "
                    f"(too few positions, a repeated vertex, or zero area): {thin[:5]}"
                )

    # Every child must point at a parent that exists. A dangling parent means
    # the hierarchy is broken, and any roll-up from chiefdom to district — which
    # is how every published statistic will be aggregated — lands in the wrong
    # place.
    for child, parent in (("ADM2", "ADM1"), ("ADM3", "ADM2")):
        kids = collections[child]["features"]
        if not all(f["properties"]["pcode"] for f in kids):
            continue  # no p-codes at all: the check above already failed it
        parents = {f["properties"]["pcode"] for f in collections[parent]["features"]}
        orphans = sorted(
            f["properties"]["name"]
            for f in kids
            if f["properties"]["parent"] not in parents
        )
        if orphans:
            problems.append(
                f"{child}: {len(orphans)} units have no parent in {parent}: {orphans[:5]}"
            )

    return problems, blocked


def lost_pcodes(collections: dict[str, dict]) -> dict[str, list[str]]:
    """Units already in data/ whose p-code the new file does not have.

    The p-code is the key: `?unit=SL0206` in links people have shared, feature
    state on the map, and every table anyone has joined to these boundaries. A
    release that renumbers the units is a decision for a person, because
    nothing that depends on the old codes fails when it lands. It just stops
    matching.

    A level with nothing on disk, or an unreadable file, has nothing to lose.
    """
    lost: dict[str, list[str]] = {}
    for level, gj in collections.items():
        try:
            landed = json.loads((DATA / f"sle-{level.lower()}.geojson").read_text())
            before = {f["properties"]["pcode"]: f["properties"]["name"] for f in landed["features"]}
        except (OSError, ValueError, KeyError, TypeError):
            continue
        after = {f["properties"]["pcode"] for f in gj["features"]}
        gone = sorted(p for p in before if p not in after)
        if gone:
            lost[level] = [f"{p} {before[p]}" for p in gone]
    return lost


# --- output -----------------------------------------------------------------


def source_changed(digest: str) -> str | None:
    """The previous landing's SHA-256, if it differs from this one.

    HDX is versioned by date, not pinned by URL, so the hash recorded last time
    is what says whether the data moved. A change is not refused — upstream
    corrections are the point of re-fetching — but it is never silent.
    """
    try:
        old = json.loads((DATA / "boundaries-provenance.json").read_text()).get("sha256")
    except (OSError, ValueError):
        return None
    return old if old and old != digest else None


def write(collections: dict[str, dict], provenance: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    for level, gj in collections.items():
        dest = DATA / f"sle-{level.lower()}.geojson"
        dest.write_text(json.dumps(gj, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"  wrote {dest.name}  ({dest.stat().st_size / 1e6:.2f} MB)")
    prov = DATA / "boundaries-provenance.json"
    provenance["counts"] = {lvl: len(gj["features"]) for lvl, gj in collections.items()}
    prov.write_text(json.dumps(provenance, indent=2, ensure_ascii=False) + "\n")
    print(f"  wrote {prov.name}")


def update_manifest(collections: dict[str, dict], blocked: dict[str, str]) -> None:
    """ROADMAP 1.5. Clearing the blocker is part of landing the data, not a
    separate step someone remembers to do afterwards — and so is setting one
    on the level that has not earned it."""
    path = DATA / "manifest.json"
    m = json.loads(path.read_text())
    admin = m["admin"]
    for lvl in admin["levels"]:
        level = lvl["id"].upper()
        lvl["count"] = len(collections[level]["features"])
        if level in blocked:
            lvl["status"] = "blocked"
            lvl["blocker"] = blocked[level]
        else:
            lvl["status"] = "ok"
            lvl.pop("blocker", None)
    admin["source"] = "OCHA COD-AB via HDX; boundaries by the Government of Sierra Leone"
    admin["licence"] = LICENCE
    admin["vintage"] = (
        "2017 provinces and districts; pre-2017 chiefdoms"
        if "ADM3" in blocked
        else "post-2017"
    )
    admin["status"] = "ok"
    admin.pop("blocker", None)
    path.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")
    print(
        "  manifest: provinces and districts unblocked"
        + (f"; still blocked: {sorted(blocked)}" if blocked else "")
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--from-file",
        type=Path,
        metavar="ZIP",
        help=f"read a downloaded *{ARCHIVE_SUFFIX} from HDX instead of fetching it",
    )
    ap.add_argument(
        "--write-manifest",
        action="store_true",
        help="also update data/manifest.json admin counts and status (ROADMAP 1.5)",
    )
    ap.add_argument(
        "--accept-new-pcodes",
        action="store_true",
        help="land a file that drops p-codes already in data/; this breaks every link and "
        "join that uses them, so read docs/methods/admin-boundaries.md first",
    )
    a = ap.parse_args()

    print("Fetching Sierra Leone boundaries — OCHA COD-AB")
    try:
        blob, source = read_file(a.from_file) if a.from_file else fetch_hdx()
        raw = read_archive(blob)
        collections = build(raw)
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError, ValueError) as e:
        print(f"\nFAILED: {e}", file=sys.stderr)
        print(
            "\nCOD-AB for Sierra Leone is published on HDX:\n"
            "  https://data.humdata.org/dataset/cod-ab-sle\n"
            f"Download the *{ARCHIVE_SUFFIX} bundle and run again with --from-file.\n"
            "Do not substitute another source without recording it in\n"
            "data/boundaries-provenance.json and docs/methods/admin-boundaries.md.",
            file=sys.stderr,
        )
        return 1

    print()
    problems, blocked = validate(collections)
    if problems:
        print("BOUNDARIES REJECTED — nothing written:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        print(
            "\nDo NOT hand-patch the missing units by splitting existing polygons.\n"
            "The boundaries of Falaba and Karene are legally defined; approximating\n"
            "them produces a file that looks authoritative and isn't.\n"
            "See docs/methods/admin-boundaries.md and ROADMAP 1.1.",
            file=sys.stderr,
        )
        return 2

    lost = lost_pcodes(collections)
    if lost and not a.accept_new_pcodes:
        print("P-CODES WOULD CHANGE — nothing written:", file=sys.stderr)
        for level, units in lost.items():
            print(
                f"  - {level}: {len(units)} units in data/ are not in this file under the "
                f"same p-code: {units[:5]}",
                file=sys.stderr,
            )
        print(
            "\nThe p-code is the join key. Shared links (?unit=SL0206) and every table\n"
            "keyed on these codes would stop matching, and nothing would say so.\n"
            "Read \"The December 2026 release\" in docs/methods/admin-boundaries.md, then\n"
            "run again with --accept-new-pcodes if the change is meant.",
            file=sys.stderr,
        )
        return 2
    for level, units in lost.items():
        print(f"  ! {level}: {len(units)} p-codes dropped, as asked: {units[:5]}")

    for level, reason in blocked.items():
        print(f"  ! {level} lands BLOCKED: {reason}")
    for note in stale_corrections(collections):
        print(f"  ! name correction no longer needed — {note}")

    digest = hashlib.sha256(blob).hexdigest()
    previous = source_changed(digest)
    if previous:
        print(
            f"  ! the source file has changed since the last landing: sha256 {previous}\n"
            f"    -> {digest}. Review `git diff data/` before committing."
        )

    provenance = {
        "source": "OCHA Common Operational Datasets — Administrative Boundaries (COD-AB)",
        "attribution": ATTRIBUTION,
        "licence": LICENCE,
        **source,
        "sha256": digest,
        "version": next(
            (f["properties"].get("version") for f in raw["ADM1"] if f.get("properties")),
            None,
        ),
        "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
        "blocked_levels": blocked,
        "name_corrections": corrections_applied(collections),
        "coordinate_decimals": COORD_DECIMALS,
        "note": (
            "Properties are normalised to pcode / name / parent / level. "
            "Join on pcode, never on name. The *_em edge-matched files are not used."
        ),
    }
    write(collections, provenance)
    if a.write_manifest:
        update_manifest(collections, blocked)

    print("\nDone. Next: python3 pipeline/boundaries/check_vintage.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
