#!/usr/bin/env python3
"""Fetch Sierra Leone administrative boundaries from OCHA COD-AB.

Stdlib only, so this runs before you install anything.

    python3 pipeline/boundaries/fetch_admin.py
    python3 pipeline/boundaries/fetch_admin.py --source geoboundaries   # fallback

Writes data/sle-adm{1,2,3}.geojson — 5 provinces, 16 districts, 190 chiefdoms —
and data/boundaries-provenance.json recording exactly where they came from.

Why COD-AB and not geoBoundaries (ROADMAP 1.1)
----------------------------------------------
geoBoundaries gbOpen SLE returns the PRE-2017 structure: 4 provinces, 14
districts, 165 chiefdoms. Sierra Leone reorganised in 2017 — Falaba was split
from Koinadugu, Karene from Bombali, and North West Province created from part
of Northern Province.

This is the join key for every statistic this project will ever publish, and a
boundary error is silent: every polygon renders, every number computes, and the
map looks completely fine. Two districts of real people would report under
their former parents, and the dataset would not reconcile with Stats SL or NDMA
figures — which means no Sierra Leonean institution could use it.

OCHA Common Operational Datasets are maintained against the current structure
and are already the reference set for NDMA and the UN clusters, so the join to
official data works by construction.

The other thing COD-AB has that geoBoundaries does not is **p-codes**. A p-code
is the stable identifier humanitarian and government data is keyed on;
geoBoundaries' `shapeID` is not, and a name is not a key — "Western Area Urban"
is spelled at least four ways across published Sierra Leone datasets. Every
feature written here carries its p-code and its parent's.

Licence: the COD-AB terms on HDX. Cite OCHA and the source authority named in
data/boundaries-provenance.json.
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"

# Post-2017 Sierra Leone.
EXPECTED = {"ADM1": 5, "ADM2": 16, "ADM3": 190}
LEVELS = {"ADM1": "provinces", "ADM2": "districts", "ADM3": "chiefdoms"}

# The 2017 reorganisation, as a presence check. Counting alone would accept a
# file with the right number of wrong units.
MUST_CONTAIN = {
    "ADM1": ["North West"],
    "ADM2": ["Falaba", "Karene"],
}

# ITOS (University of Georgia) hosts the COD-AB services on OCHA's behalf. This
# is the machine-readable route; HDX serves the same data as shapefile zips,
# which would need a GIS stack this script deliberately does not depend on.
ITOS = "https://codgis.itos.uga.edu/arcgis/rest/services/COD_External/SLE_pcode/FeatureServer"

# geoBoundaries, kept only as an explicitly-requested fallback. It is the wrong
# vintage and the script says so loudly.
GEOBOUNDARIES = (
    "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData"
    "/gbOpen/SLE/{lvl}/geoBoundaries-SLE-{lvl}_simplified.geojson"
)

TIMEOUT = 180
PAGE = 1000
UA = {"User-Agent": "slmap/0.1 (+https://github.com/moseskolleh/slmap)"}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def get_json(url: str) -> dict:
    return json.loads(get(url))


# --- COD-AB via the ITOS feature service -----------------------------------


def discover_layers() -> dict[str, int]:
    """Map ADM1/2/3 to layer ids. The ordering is not guaranteed, so read it
    rather than assuming it."""
    meta = get_json(f"{ITOS}?f=json")
    found: dict[str, int] = {}
    for layer in meta.get("layers", []):
        name = str(layer.get("name", "")).lower()
        for level in LEVELS:
            if level.lower() in name and level not in found:
                found[level] = int(layer["id"])
    missing = set(LEVELS) - set(found)
    if missing:
        raise RuntimeError(
            f"{ITOS} exposes no layer for {sorted(missing)}; "
            f"saw {[la.get('name') for la in meta.get('layers', [])]}"
        )
    return found


def fetch_layer(layer_id: int) -> list[dict]:
    """Page through an ArcGIS layer. Services cap a response at a few thousand
    features and say so via exceededTransferLimit; 190 chiefdoms fits in one
    page today, but paging costs four lines and removes the cliff."""
    features: list[dict] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode(
            {
                "where": "1=1",
                "outFields": "*",
                "outSR": "4326",
                "f": "geojson",
                "resultOffset": offset,
                "resultRecordCount": PAGE,
            }
        )
        page = get_json(f"{ITOS}/{layer_id}/query?{query}")
        if "error" in page:
            raise RuntimeError(f"feature service error: {page['error']}")
        batch = page.get("features", [])
        features.extend(batch)
        if len(batch) < PAGE:
            return features
        offset += PAGE


def normalise(feature: dict, level: str) -> dict:
    """Reduce COD-AB's property soup to the four fields the rest of the project
    uses, and fail loudly if the p-code is not there.

    COD-AB ships a column per language and per level. Keeping all of it would
    triple the file for no benefit; keeping none of the p-codes would throw
    away the only stable key. Names are kept for display only — never join on
    them.
    """
    props = feature.get("properties") or {}
    n = int(level[-1])
    pcode = props.get(f"ADM{n}_PCODE") or props.get(f"admin{n}Pcode")
    name = props.get(f"ADM{n}_EN") or props.get(f"admin{n}Name_en")
    parent = None
    if n > 1:
        parent = props.get(f"ADM{n - 1}_PCODE") or props.get(f"admin{n - 1}Pcode")

    if not pcode or not name:
        raise RuntimeError(
            f"{level} feature has no p-code or name; got properties {sorted(props)}. "
            f"The upstream schema has changed — do not publish around this."
        )

    return {
        "type": "Feature",
        "properties": {
            "pcode": pcode,
            "name": name,
            "parent": parent,
            "level": level.lower(),
        },
        "geometry": feature.get("geometry"),
    }


def fetch_codab() -> tuple[dict[str, dict], dict]:
    layers = discover_layers()
    collections: dict[str, dict] = {}
    for level in LEVELS:
        print(f"  {level} ({LEVELS[level]}) ... ", end="", flush=True)
        raw = fetch_layer(layers[level])
        features = [normalise(f, level) for f in raw]
        collections[level] = {"type": "FeatureCollection", "features": features}
        n = len(features)
        flag = "" if n == EXPECTED[level] else f"  <-- EXPECTED {EXPECTED[level]}"
        print(f"{n} features{flag}")
    provenance = {
        "source": "OCHA Common Operational Datasets — Administrative Boundaries (COD-AB)",
        "service": ITOS,
        "layers": layers,
        "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
        "vintage": "post-2017",
        "note": (
            "Properties are normalised to pcode / name / parent / level. "
            "Join on pcode, never on name."
        ),
    }
    return collections, provenance


# --- geoBoundaries, the wrong-vintage fallback ------------------------------


def fetch_geoboundaries() -> tuple[dict[str, dict], dict]:
    print(
        "  ! geoBoundaries gbOpen is the PRE-2017 structure. It is here so a\n"
        "    contributor with no COD-AB access can still render a map. It must\n"
        "    never be the source of a published per-unit statistic.\n"
    )
    collections: dict[str, dict] = {}
    for level in LEVELS:
        print(f"  {level} ({LEVELS[level]}) ... ", end="", flush=True)
        gj = json.loads(get(GEOBOUNDARIES.format(lvl=level)))
        features = [
            {
                "type": "Feature",
                # geoBoundaries has no p-code. Say so explicitly rather than
                # emitting a field that looks like a key and is not.
                "properties": {
                    "pcode": None,
                    "name": f["properties"].get("shapeName"),
                    "parent": None,
                    "level": level.lower(),
                },
                "geometry": f["geometry"],
            }
            for f in gj["features"]
        ]
        collections[level] = {"type": "FeatureCollection", "features": features}
        print(f"{len(features)} features")
    return collections, {
        "source": "geoBoundaries gbOpen SLE",
        "service": GEOBOUNDARIES,
        "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
        "vintage": "pre-2017",
        "note": "WRONG VINTAGE. No p-codes. Do not publish per-unit statistics.",
    }


# --- validation -------------------------------------------------------------


def validate(collections: dict[str, dict]) -> list[str]:
    """Everything that must hold before these files can be a join key."""
    problems: list[str] = []

    for level, expected in EXPECTED.items():
        feats = collections[level]["features"]
        if len(feats) != expected:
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

    # Every child must point at a parent that exists. A dangling parent means
    # the hierarchy is broken, and any roll-up from chiefdom to district — which
    # is how every published statistic will be aggregated — lands in the wrong
    # place. Only meaningful where there are p-codes to check.
    for child, parent in (("ADM2", "ADM1"), ("ADM3", "ADM2")):
        kids = collections[child]["features"]
        if not all(f["properties"]["pcode"] for f in kids):
            continue  # no p-codes at all: the count check above already failed it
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

    return problems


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


def update_manifest(collections: dict[str, dict], provenance: dict) -> None:
    """ROADMAP 1.5. Clearing the blocker is part of landing the data, not a
    separate step someone remembers to do afterwards."""
    path = DATA / "manifest.json"
    m = json.loads(path.read_text())
    admin = m["admin"]
    for lvl in admin["levels"]:
        lvl["count"] = len(collections[lvl["id"].upper()]["features"])
    admin["source"] = provenance["source"]
    admin["vintage"] = provenance["vintage"]
    if provenance["vintage"] == "post-2017":
        admin["licence"] = "OCHA COD-AB terms — see data/boundaries-provenance.json"
        admin["status"] = "ok"
        admin.pop("blocker", None)
        print("  manifest: admin unblocked")
    else:
        admin["status"] = "blocked"
        print("  manifest: admin still blocked (wrong vintage)")
    path.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--source",
        choices=["codab", "geoboundaries"],
        default="codab",
        help="codab (default) is the only one that may back a published statistic",
    )
    ap.add_argument(
        "--write-manifest",
        action="store_true",
        help="also update data/manifest.json admin counts and status (ROADMAP 1.5)",
    )
    a = ap.parse_args()

    print(f"Fetching Sierra Leone boundaries — source: {a.source}")
    try:
        collections, provenance = (
            fetch_codab() if a.source == "codab" else fetch_geoboundaries()
        )
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as e:
        print(f"\nFAILED: {e}", file=sys.stderr)
        print(
            "\nCOD-AB is served by ITOS on OCHA's behalf and is occasionally down.\n"
            "The same data is on HDX as a shapefile bundle:\n"
            "  https://data.humdata.org/dataset/cod-ab-sle\n"
            "Do not substitute another source without recording it in\n"
            "data/boundaries-provenance.json and docs/methods/admin-boundaries.md.",
            file=sys.stderr,
        )
        return 1

    print()
    problems = validate(collections)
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

    write(collections, provenance)
    if a.write_manifest:
        update_manifest(collections, provenance)

    print("\nDone. Next: python3 pipeline/boundaries/check_vintage.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
