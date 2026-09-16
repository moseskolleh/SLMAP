#!/usr/bin/env python3
"""Population exposure per admin unit.

The layer most likely to end up in a headline, and therefore the one that most
needs its uncertainty published alongside it. Never emit a single figure without
the sensitivity range.

See docs/methods/population-exposure.md.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402


def compute(admin_geojson: Path, flood_cog: Path, pop_cog: Path) -> dict:
    """Sum WorldPop where flood frequency exceeds the threshold, per admin unit.

    Emits the headline at EXPOSURE_THRESHOLD plus the alternates in
    EXPOSURE_SENSITIVITY, so a reader can see how much weight the number carries.
    """
    raise NotImplementedError(
        "Implement with exactextract once flood-frequency has been validated. "
        "Publishing an exposure count on an unvalidated flood layer would put a "
        "quotable number behind an unchecked one."
    )


def main() -> int:
    print("Population exposure — blocked on flood-frequency validation.")
    print(f"  threshold    {C.EXPOSURE_THRESHOLD:.0%} of observations")
    print(f"  sensitivity  {', '.join(f'{t:.0%}' for t in C.EXPOSURE_SENSITIVITY)}")
    print("\n  Deliberately not implemented yet. See the docstring.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
