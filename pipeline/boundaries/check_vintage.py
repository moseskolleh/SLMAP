#!/usr/bin/env python3
"""The boundary gate. ROADMAP 0.3, 1.2.

    python3 pipeline/boundaries/check_vintage.py

Sierra Leone has 5 provinces, 16 districts and 190 chiefdoms. The files in
data/ are geoBoundaries gbOpen SLE, which is the pre-2017 structure: 4, 14 and
165. docs/methods/admin-boundaries.md requires this be a machine check, not a
human one, because a boundary error is silent — every polygon renders, every
statistic computes, and the map looks completely fine.

What this exits non-zero on needs stating precisely, because it is not quite
what you would first reach for.

Failing the build outright on "counts != expected" would leave CI red from the
first commit until ROADMAP 1.1 lands, and a permanently red build is one nobody
reads — which is the opposite of a gate. What actually has to be impossible is
publishing *around* the problem. So:

  * counts wrong AND the manifest says so  -> exit 0, with a loud warning.
    This is the repository being honest about a known blocker.
  * counts wrong AND the manifest does not -> exit 1. Someone has cleared the
    blocker without fixing the data, and per-unit statistics are now publishable
    on boundaries that would put two districts of real people in the wrong unit.
  * counts wrong AND the manifest disagrees with the files on disk -> exit 1.
  * counts right -> exit 0, and pipeline/tests/test_boundaries.py will fail its
    strict-xfail until the now-obsolete marker is removed.

publish.py enforces the other half: while the manifest is blocked, no layer
carrying a per-unit number can reach status "ready".
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

# Post-2017 Sierra Leone. Falaba was split from Koinadugu, Karene from Bombali,
# and North West Province created from part of Northern Province.
EXPECTED = {"adm1": ("Province", 5), "adm2": ("District", 16), "adm3": ("Chiefdom", 190)}


def count(level: str) -> int | None:
    path = DATA / f"sle-{level}.geojson"
    if not path.exists():
        return None
    return len(json.loads(path.read_text())["features"])


def main() -> int:
    manifest = json.loads((DATA / "manifest.json").read_text())
    admin = manifest["admin"]
    by_id = {lvl["id"]: lvl for lvl in admin["levels"]}

    failures: list[str] = []
    mismatched: list[str] = []

    print(f"{'Level':10s} {'on disk':>8s} {'manifest':>9s} {'expected':>9s}")
    for level, (label, expected) in EXPECTED.items():
        actual = count(level)
        lvl = by_id.get(level)
        if lvl is None:
            failures.append(f"manifest has no admin level {level!r}")
            continue
        if actual is None:
            failures.append(f"data/sle-{level}.geojson is missing")
            continue

        flag = "" if actual == expected else "  <-- WRONG VINTAGE"
        print(f"{label:10s} {actual:8d} {lvl['count']:9d} {expected:9d}{flag}")

        if lvl["count"] != actual:
            failures.append(
                f"manifest says {level} has {lvl['count']} features; "
                f"data/sle-{level}.geojson actually has {actual}"
            )
        if lvl["expected"] != expected:
            failures.append(
                f"manifest expects {lvl['expected']} for {level}; Sierra Leone has {expected}"
            )
        if actual != expected:
            mismatched.append(level)

    blocked = admin.get("status") == "blocked"

    if mismatched and not blocked:
        failures.append(
            f"levels {mismatched} are the wrong vintage but admin.status is "
            f"{admin.get('status')!r}, not 'blocked'. Nothing stops a per-unit "
            f"statistic being published on them."
        )
    if blocked and not admin.get("blocker"):
        failures.append("admin.status is 'blocked' with no blocker explaining why")

    print()
    if failures:
        print("BOUNDARY GATE FAILED:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        print(
            "\nSee docs/methods/admin-boundaries.md and ROADMAP 1.1.\n"
            "Do NOT hand-patch the missing units by splitting existing polygons:\n"
            "the boundaries of Falaba and Karene are legally defined, and\n"
            "approximating them produces a file that looks authoritative and isn't.",
            file=sys.stderr,
        )
        return 1

    if mismatched:
        print(
            "BLOCKED, and correctly declared.\n"
            f"  {admin.get('source')} ({admin.get('vintage')}) is the wrong vintage.\n"
            "  No per-unit statistic may be published. Replace with OCHA COD-AB\n"
            "  from HDX — ROADMAP 1.1. publish.py will refuse to promote any\n"
            "  layer carrying a per-unit number while this holds."
        )
        return 0

    print("Boundaries are the current post-2017 structure. 5 / 16 / 190.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
