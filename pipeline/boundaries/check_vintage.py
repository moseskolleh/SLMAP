#!/usr/bin/env python3
"""The boundary gate. ROADMAP 0.3, 1.2.

    python3 pipeline/boundaries/check_vintage.py

Sierra Leone has 5 provinces, 16 districts and 190 chiefdoms. The files in
data/ are OCHA COD-AB: current at province and district level, but its
chiefdom level is the 149 pre-2017 chiefdoms (167 units with the Western Area
and city units). docs/methods/admin-boundaries.md requires this be a machine
check, not a human one, because a boundary error is silent — every polygon
renders, every statistic computes, and the map looks completely fine.

Blocking is per level. A boundary set can be current at one level and not at
another, and that is exactly the state the repository is in: districts may
carry a published number, chiefdoms may not.

What this exits non-zero on needs stating precisely, because it is not quite
what you would first reach for.

Failing the build outright on "counts != expected" would leave CI red from the
first commit until ROADMAP 1.1 lands, and a permanently red build is one nobody
reads — which is the opposite of a gate. What actually has to be impossible is
publishing *around* the problem. So:

  * a level's count wrong AND that level (or the whole admin set) is declared
    blocked, with a reason -> exit 0, with a loud warning. This is the
    repository being honest about a known blocker.
  * a level's count wrong AND nothing declares it -> exit 1. Someone has
    cleared the blocker without fixing the data, and per-unit statistics are
    now publishable on boundaries that would put real people in the wrong unit.
  * a level declared blocked with no reason -> exit 1.
  * counts that disagree with the files on disk -> exit 1.
  * all counts right -> exit 0. The tests that record today's blocked chiefdom
    level then fail until they are updated with it — see "When COD-AB carries
    the 190" in docs/methods/admin-boundaries.md.
  * the same level id twice -> exit 1.

publish.py enforces the other half: no layer carrying a per-unit number can
reach status "ready" on a blocked level.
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

    # One entry per level. A second entry with the same id would be read by
    # this script (last wins), publish.py and the app (first wins) as different
    # levels — a shadow "ok" entry could hide a blocked one from both.
    ids = [lvl["id"] for lvl in admin["levels"]]
    if len(set(ids)) != len(ids):
        failures.append(
            f"admin level ids are not unique: {sorted({i for i in ids if ids.count(i) > 1})}"
        )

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

    all_blocked = admin.get("status") == "blocked"
    if all_blocked and not admin.get("blocker"):
        failures.append("admin.status is 'blocked' with no blocker explaining why")

    for level, lvl in by_id.items():
        if lvl.get("status") == "blocked" and not lvl.get("blocker"):
            failures.append(f"{level} is blocked with no blocker explaining why")

    undeclared = [
        lvl for lvl in mismatched if not all_blocked and by_id[lvl].get("status") != "blocked"
    ]
    if undeclared:
        failures.append(
            f"levels {undeclared} are the wrong vintage but neither the level nor "
            f"admin.status says 'blocked'. Nothing stops a per-unit statistic being "
            f"published on them."
        )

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
        declared = [
            lvl for lvl in EXPECTED
            if lvl not in mismatched and by_id[lvl].get("status") == "blocked"
        ]
        ok = [
            lvl for lvl in EXPECTED
            if lvl not in mismatched and lvl not in declared and not all_blocked
        ]
        print(f"BLOCKED at {mismatched + declared}, and correctly declared.")
        print(f"  {admin.get('source')} — {admin.get('vintage')}.")
        for level in mismatched + declared:
            print(f"  {level}: {by_id[level].get('blocker') or admin.get('blocker')}")
        if ok:
            print(f"  Current, and safe to publish per-unit numbers on: {ok}.")
        print(
            "  publish.py refuses to promote a per-unit layer on a blocked level,\n"
            "  or one that does not declare its adminLevel while any level is blocked."
        )
        return 0

    print("Boundaries are the current post-2017 structure. 5 / 16 / 190.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
