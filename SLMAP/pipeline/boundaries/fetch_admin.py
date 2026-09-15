#!/usr/bin/env python3
"""Fetch Sierra Leone administrative boundaries from geoBoundaries.

Stdlib only, so this runs before you install anything.

    python3 pipeline/boundaries/fetch_admin.py

Writes data/sle-adm{1,2,3}.geojson — 5 provinces, 16 districts, 190 chiefdoms.
Licence: CC BY 4.0. Cite geoBoundaries (Runfola et al. 2020).
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"

BASE = (
    "https://github.com/wmgeolab/geoBoundaries/raw/main/releaseData"
    "/gbOpen/SLE/{lvl}/geoBoundaries-SLE-{lvl}_simplified.geojson"
)
LEVELS = {"ADM1": "provinces", "ADM2": "districts", "ADM3": "chiefdoms"}
# Post-2017 Sierra Leone. geoBoundaries gbOpen currently returns the PRE-2017
# structure (4/14/165) — see docs/methods/admin-boundaries.md.
EXPECTED = {"ADM1": 5, "ADM2": 16, "ADM3": 190}
TIMEOUT = 180


def fetch(level: str) -> bool:
    url = BASE.format(lvl=level)
    dest = DATA / f"sle-{level.lower()}.geojson"
    print(f"  {level} ({LEVELS[level]}) ... ", end="", flush=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "salone-watch/0.1"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"FAILED ({e})")
        return False

    try:
        gj = json.loads(raw)
        n = len(gj["features"])
    except (json.JSONDecodeError, KeyError):
        print("FAILED (not valid GeoJSON — upstream may have moved)")
        return False

    dest.write_bytes(raw)
    names = sorted(
        f["properties"].get("shapeName", "?") for f in gj["features"]
    )
    exp = EXPECTED[level]
    flag = "" if n == exp else f"  <-- EXPECTED {exp}"
    print(f"{n} features -> {dest.name}{flag}")
    if n <= 20:
        print(f"      {', '.join(names)}")
    return True


def main() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    print("Fetching Sierra Leone boundaries from geoBoundaries (CC BY 4.0)")
    ok = [fetch(lvl) for lvl in LEVELS]
    if not all(ok):
        print(
            "\nSome levels failed. geoBoundaries can be slow from some networks;\n"
            "re-run, or download by hand from https://www.geoboundaries.org/",
            file=sys.stderr,
        )
        return 1
    print()
    bad = []
    for lvl in LEVELS:
        f = DATA / f"sle-{lvl.lower()}.geojson"
        if f.exists():
            n = len(json.loads(f.read_text())["features"])
            if n != EXPECTED[lvl]:
                bad.append(f"{lvl}: got {n}, expected {EXPECTED[lvl]}")
    if bad:
        print("WRONG BOUNDARY VINTAGE — do not publish per-unit statistics:")
        for b in bad:
            print(f"  {b}")
        print(
            "\ngeoBoundaries gbOpen SLE predates the 2017 reorganisation.\n"
            "Missing North West Province, Falaba and Karene districts, 25 chiefdoms.\n"
            "Replace with OCHA COD-AB from HDX. See docs/methods/admin-boundaries.md\n"
        )
        return 2

    print("Done. Next: python3 pipeline/publish.py --dry-run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
