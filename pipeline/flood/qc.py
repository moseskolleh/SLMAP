"""The flood export's numbers are what the method says they are. ROADMAP 3.2,
3.3, 3.8.

Every pixel of the export is two numbers from one Sentinel-1 stack:

    n_obs      how many valid observations the pixel had: a whole number,
               at least MIN_VALID_OBSERVATIONS, or Earth Engine masked it
    frequency  in how many of them it was water, over n_obs: wet / n_obs for
               a whole number wet, so frequency x n_obs is a whole number

or EXPORT_NODATA in both. Those facts are invariants, and checking them is
how a wrong export is caught before anyone sees it: bands in the other order,
a frequency scaled to a percentage, values resampled on the way, a mask
applied to one band and not the other, or an export that is all no-data and
would replace a good layer with an empty one. Nothing is patched up here — a
pixel Earth Engine should have masked is refused, never re-masked — so a
failure is a reason for a person to look, with the staged export kept.

check_block checks one block and summarises it; verify streams a merged
file through it, block by block, and returns the QCReport that the step
summary, the handoff and the done-marker carry, so drift from month to month
can be checked once there are months to compare.

numpy only: staging.py does the reading.
"""
from __future__ import annotations

import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import staging  # noqa: E402
from flood import run as R  # noqa: E402

#: frequency x n_obs may be this many n_obs away from a whole number. float32
#: rounds wet / n_obs to within 2^-24 of itself, so f x n is within
#: n x 2^-24 of wet; the bound allows four times that. Bands swapped, a x100
#: scaling or any resampling are off by far more.
RESIDUAL_PER_OBSERVATION = 2.0**-22

#: Sentinel-1 never observes a pixel more than twice a day, even with two
#: satellites on overlapping tracks: a sanity bound, not a model.
MAX_OBSERVATIONS_PER_DAY = 2

#: The histogram's bins: ten of width 0.1 over [0, 1], the last closed.
BINS = 10

#: A frequency at least this high is reported as a share of valid pixels.
#: Open ocean left valid outside JRC's coverage reads as always wet, and
#: this is where it would show.
HIGH = 0.8

# The checks, in the order they are reported, and what failing each means.
NOT_FINITE = "not a number"
MASK_MISMATCH = "masked in one band only"
FREQUENCY_RANGE = "frequency outside 0-1"
N_NOT_WHOLE = "n_obs not a whole number"
N_TOO_FEW = "n_obs below MIN_VALID_OBSERVATIONS"
N_TOO_MANY = "n_obs above the possible"
NOT_WET_OVER_N = "frequency x n_obs not a whole number"
CHECKS = {
    NOT_FINITE: "NaN or infinite in either band",
    MASK_MISMATCH: f"{C.EXPORT_NODATA:g} in one band and a number in the other",
    FREQUENCY_RANGE: "a fraction cannot be below 0 or above 1: bands swapped, or scaled",
    N_NOT_WHOLE: "a count of observations is a whole number: bands swapped, or resampled",
    N_TOO_FEW: (
        f"Earth Engine masks pixels with fewer than {C.MIN_VALID_OBSERVATIONS} valid "
        f"observations; these were not masked, and are refused, never re-masked here"
    ),
    N_TOO_MANY: f"more than {MAX_OBSERVATIONS_PER_DAY} observations a day since "
                f"{C.FLOOD_START}",
    NOT_WET_OVER_N: (
        "frequency is not a whole number of wet observations over n_obs: bands swapped, "
        "scaled or resampled"
    ),
}


def max_observations(end: str) -> int:
    """The most valid observations a pixel can have from FLOOD_START up to
    `end` (exclusive)."""
    days = (date.fromisoformat(end) - date.fromisoformat(C.FLOOD_START)).days
    return MAX_OBSERVATIONS_PER_DAY * days


@dataclass(frozen=True)
class Failure:
    """Pixels that broke one check: how many, and the first one found, in
    the whole file's row and column."""

    check: str
    count: int
    row: int
    col: int
    example: str

    def message(self) -> str:
        return (
            f"{self.check}: {self.count:,} pixel(s), first at row {self.row}, column "
            f"{self.col} ({self.example}). {CHECKS[self.check]}"
        )


@dataclass(frozen=True)
class BlockStats:
    """One block's checks and the sums the whole file's report is built from.
    The statistics cover valid pixels: a number in both bands."""

    pixels: int
    valid: int
    f_sum: float
    f_min: float
    f_max: float
    f_hist: np.ndarray  # BINS counts
    high: int
    n_hist: np.ndarray  # count of valid pixels by whole n_obs, 0..max_obs
    max_residual: float
    failures: tuple[Failure, ...]


def check_block(f, n, *, min_obs: int, max_obs: int, row_off: int = 0,
                col_off: int = 0) -> BlockStats:
    """Check one block's frequency `f` and n_obs `n` against the invariants
    in the module docstring. `row_off` and `col_off` place the block in the
    file, so a failure names the pixel in the file, not in the block."""
    f, n = np.asarray(f), np.asarray(n)
    if f.shape != n.shape or f.ndim != 2:
        raise ValueError(f"frequency {f.shape} and n_obs {n.shape} must be one 2-D shape")
    nodata = C.EXPORT_NODATA
    failures = []

    def fail(check: str, bad: np.ndarray):
        count = int(bad.sum())
        if count:
            r, c = (int(i) for i in np.unravel_index(np.argmax(bad), bad.shape))
            failures.append(Failure(check, count, row_off + r, col_off + c,
                                    f"frequency {f[r, c]!r}, n_obs {n[r, c]!r}"))

    finite = np.isfinite(f) & np.isfinite(n)
    fail(NOT_FINITE, ~finite)
    f_masked, n_masked = f == nodata, n == nodata
    fail(MASK_MISMATCH, finite & (f_masked != n_masked))
    valid = finite & ~f_masked & ~n_masked
    fail(FREQUENCY_RANGE, valid & ((f < 0) | (f > 1)))
    whole = n == np.floor(n)
    fail(N_NOT_WHOLE, valid & ~whole)
    fail(N_TOO_FEW, valid & (n < min_obs))
    fail(N_TOO_MANY, valid & (n > max_obs))

    # In float64, where f x n is exact enough to judge; zero off the valid
    # pixels, so NaN and no-data never enter the arithmetic.
    f64 = np.where(valid, f, 0).astype(np.float64)
    n64 = np.where(valid, n, 0).astype(np.float64)
    product = f64 * n64
    residual = np.abs(product - np.rint(product))
    fail(NOT_WET_OVER_N, valid & (residual > n64 * RESIDUAL_PER_OBSERVATION))

    fv = f64[valid]
    countable = valid & whole & (n >= 0) & (n <= max_obs)
    return BlockStats(
        pixels=int(f.size),
        valid=int(fv.size),
        f_sum=float(fv.sum()),
        f_min=float(fv.min()) if fv.size else np.inf,
        f_max=float(fv.max()) if fv.size else -np.inf,
        f_hist=np.histogram(fv, bins=BINS, range=(0.0, 1.0))[0],
        high=int((fv >= HIGH).sum()),
        n_hist=np.bincount(n[countable].astype(np.int64), minlength=max_obs + 1),
        max_residual=float(residual[valid].max()) if fv.size else 0.0,
        failures=tuple(failures),
    )


@dataclass(frozen=True)
class QCReport:
    """The whole export, summarised over its valid pixels. ROADMAP 3.8.

    None where there are no valid pixels to summarise. Percentiles of n_obs
    are nearest-rank (numpy's 'inverted_cdf'): always an observed count.
    """

    pixels: int
    valid: int
    valid_fraction: float
    frequency_min: float | None
    frequency_mean: float | None
    frequency_max: float | None
    #: Valid pixels by frequency, in BINS bins of 0.1 from 0 to 1.
    frequency_histogram: tuple[int, ...]
    #: The share of valid pixels with frequency at least HIGH.
    share_high: float | None
    n_obs_p5: int | None
    n_obs_p50: int | None
    n_obs_p95: int | None
    #: The largest distance of frequency x n_obs from a whole number.
    max_residual: float | None

    def as_dict(self) -> dict:
        """For JSON: the step summary, the handoff, the done-marker."""
        return asdict(self)


def _percentile(hist: np.ndarray, q: float) -> int | None:
    total = int(hist.sum())
    if not total:
        return None
    return int(np.searchsorted(np.cumsum(hist), q * total, side="left"))


class Tally:
    """BlockStats added up into one QCReport and one list of failures."""

    def __init__(self, max_obs: int):
        self.pixels = self.valid = self.high = 0
        self.f_sum, self.f_min, self.f_max, self.max_residual = 0.0, np.inf, -np.inf, 0.0
        self.f_hist = np.zeros(BINS, dtype=np.int64)
        self.n_hist = np.zeros(max_obs + 1, dtype=np.int64)
        self._failures: dict[str, Failure] = {}

    def add(self, s: BlockStats) -> None:
        self.pixels += s.pixels
        self.valid += s.valid
        self.high += s.high
        self.f_sum += s.f_sum
        self.f_min, self.f_max = min(self.f_min, s.f_min), max(self.f_max, s.f_max)
        self.max_residual = max(self.max_residual, s.max_residual)
        self.f_hist += s.f_hist
        self.n_hist += s.n_hist
        for fl in s.failures:
            seen = self._failures.get(fl.check)
            self._failures[fl.check] = fl if seen is None else Failure(
                seen.check, seen.count + fl.count, seen.row, seen.col, seen.example)

    def failures(self) -> list[Failure]:
        return [self._failures[c] for c in CHECKS if c in self._failures]

    def report(self) -> QCReport:
        any_valid = self.valid > 0
        return QCReport(
            pixels=self.pixels,
            valid=self.valid,
            valid_fraction=self.valid / self.pixels if self.pixels else 0.0,
            frequency_min=self.f_min if any_valid else None,
            frequency_mean=self.f_sum / self.valid if any_valid else None,
            frequency_max=self.f_max if any_valid else None,
            frequency_histogram=tuple(int(x) for x in self.f_hist),
            share_high=self.high / self.valid if any_valid else None,
            n_obs_p5=_percentile(self.n_hist, 0.05),
            n_obs_p50=_percentile(self.n_hist, 0.50),
            n_obs_p95=_percentile(self.n_hist, 0.95),
            max_residual=self.max_residual if any_valid else None,
        )


def verify(path: Path, run: R.RunId) -> QCReport:
    """Check the merged export of `run` at `path`, and return its QCReport.
    ROADMAP 3.2.

    First its structure (staging.verify_structure: the grid and bands the run
    asked for); then every pixel, 512 x 512 at a time; then, for the country
    run, that at least EXPORT_MIN_VALID_FRACTION of it is valid. The canary
    is exempt from that floor: Freetown is part sea, and the canary exists to
    test the path, not to publish.

    Raises staging.ExportInvalid listing every check that failed, with the
    report attached when the pixels were read.
    """
    staging.verify_structure(path, bbox=run.bbox, spec=R.EXPORT)
    tally = Tally(max_obs := max_observations(run.end))
    for r0, c0, data in staging.blocks(path):
        tally.add(check_block(data[0], data[1], min_obs=C.MIN_VALID_OBSERVATIONS,
                              max_obs=max_obs, row_off=r0, col_off=c0))
    report = tally.report()
    problems = [fl.message() for fl in tally.failures()]
    if not run.canary and report.valid_fraction < C.EXPORT_MIN_VALID_FRACTION:
        problems.append(
            f"only {report.valid_fraction:.1%} of the export is valid, under "
            f"EXPORT_MIN_VALID_FRACTION ({C.EXPORT_MIN_VALID_FRACTION:.0%}): published, it "
            f"would replace the layer with an empty one"
        )
    if problems:
        raise staging.ExportInvalid(problems, report)
    return report
