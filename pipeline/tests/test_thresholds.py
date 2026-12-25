"""Every threshold in config.py must appear, with the same value, in its
methods doc. ROADMAP 0.9.

config.py states the rule and the reason: "If a threshold appears in a methods
doc, it must appear here too, with the same value. Divergence between the two
is how a dataset quietly becomes a lie." This file is that rule as a machine
check, because a rule nothing enforces is a wish.

How it works. Each threshold declares how it is written in prose — 0.20 is
"20%" to a reader, not "0.2" — so changing the constant changes what the test
looks for, and the doc has to be updated with it.

Where a doc section is still "TO BE WRITTEN", the threshold is recorded as
pending rather than skipped silently: the test asserts the marker is still
there, so the moment someone finishes the section without writing the numbers
down, this fails.
"""
import calendar
import json
import re
from dataclasses import dataclass
from pathlib import Path

import config as C
import pytest

DOCS = Path(__file__).resolve().parents[2] / "docs" / "methods"

TO_BE_WRITTEN = "TO BE WRITTEN"


@dataclass(frozen=True)
class Threshold:
    """A constant in config.py and how it must read in its methods page."""

    name: str
    doc: str
    #: How the value is written in prose. Derived from the constant, so the
    #: doc cannot silently fall out of step with the code.
    render: object
    #: True while the doc section that should carry it is still unwritten.
    pending: bool = False
    note: str = ""

    @property
    def value(self):
        return getattr(C, self.name)

    @property
    def expected_strings(self) -> list[str]:
        out = self.render(self.value)  # type: ignore[operator]
        return [out] if isinstance(out, str) else list(out)


def names(pcodes: tuple[str, ...]) -> list[str]:
    """The districts, as a reader knows them."""
    features = json.loads((C.DATA / "sle-adm2.geojson").read_text())["features"]
    of = {f["properties"]["pcode"]: f["properties"]["name"] for f in features}
    return [of[p] for p in pcodes]


#: Numbers that the pages write as words.
WORDS = {1: "one", 2: "two", 9: "nine", 12: "twelve"}


THRESHOLDS: list[Threshold] = [
    # --- where water has been seen -----------------------------------------
    Threshold("FLOOD_START", "water-seen", lambda v: f"since {v[:4]}"),
    Threshold("WOFS_MIN_CLEAR_VIEWS", "water-seen", lambda v: f"fewer than {v} clear views"),
    Threshold("WOFS_PERMANENT_WATER", "water-seen", lambda v: f"{v:.0%} of its clear views"),
    Threshold("WOFS_PIXEL_M", "water-seen", lambda v: f"one of {v} m"),
    Threshold("WOFS_LEFT_OUT", "water-seen", names),
    Threshold("WOFS_TOWN_BUILT", "water-seen", lambda v: f"{v:.0%} of the ground"),
    Threshold("WOFS_TOWN_REACH_M", "water-seen", lambda v: f"within {v} m of it"),
    Threshold("OVERVIEW_MIN_VALID_FRACTION", "water-seen",
              lambda v: f"{v:.0%} of its footprint"),
    # --- under water in the rains ------------------------------------------
    Threshold("RAINS_MONTHS", "water-in-rains",
              lambda v: "**{} to {}**".format(*(calendar.month_name[m] for m in v))),
    Threshold("RAINS_APART_DAYS", "water-in-rains",
              lambda v: [f"closer than {v} days", f"**{v} days** or more",
                         f"gone within {WORDS[v]} days"]),
    Threshold("RAINS_BEST_ANGLE", "water-in-rains",
              lambda v: [f"nearest to {v} degrees", f"**{v} degrees**"]),
    Threshold("S1_WATER_THRESHOLD_DB", "water-in-rains",
              lambda v: [f"below −{abs(v):g} dB", f"**−{abs(v):g} dB**"]),
    Threshold("RADAR_AROUND_M", "water-in-rains",
              lambda v: [f"middle value within {v} m", f"**within {v} m**"]),
    Threshold("RAINS_TIDE_DAYS", "water-in-rains",
              lambda v: [f"In the {v} days before", f"**the {v} days before**"]),
    Threshold("RAINS_SEASONS", "water-in-rains",
              lambda v: [f"In how many of the last {WORDS[v]} rainy seasons",
                         f"**the last {WORDS[v]}**"]),
    Threshold("RAINS_WET_PASSES", "water-in-rains",
              lambda v: [f"on {WORDS[v]} evenings of it or more", f"water on {v} passes or more",
                         f"**{v} passes or more**"]),
    Threshold("RAINS_MIN_PASSES", "water-in-rains",
              lambda v: [f"seen on fewer than {v} passes", f"**fewer than {v} passes**"]),
    Threshold("RAINS_SHORE_M", "water-in-rains",
              lambda v: [f"and {v} m along them", f"**{v} m along them**"]),
    Threshold("RAINS_HARD_M", "water-in-rains",
              lambda v: [f"and {v} m around it", f"**{v} m around it**"]),
    Threshold("RAINS_AIRFIELDS", "water-in-rains",
              lambda v: ["the airfields of " + " and ".join(name for name, *_ in v),
                         *(f"**{name}**, {metres:,} m" for name, *_, metres in v)]),
    Threshold("RAINS_SLOPE_DEG", "water-in-rains",
              lambda v: [f"turned {v} degrees or more from level", f"**{v} degrees or more**"]),
    Threshold("RAINS_SLOPE_M", "water-in-rains",
              lambda v: [f"more than half of the ground within {v} m is turned",
                         f"more than half of the ground | **within {v} m**"]),
    Threshold("RAINS_OVERVIEW_FRACTION", "water-in-rains",
              lambda v: f"{v:.0%} of its footprint"),
    Threshold("WOFS_PERMANENT_WATER", "water-in-rains",
              lambda v: f"water in {v:.0%} of Landsat's clear views or more"),
    # --- flood frequency ---------------------------------------------------
    Threshold("FLOOD_START", "flood-frequency", lambda v: v[:4]),
    Threshold(
        "MIN_VALID_OBSERVATIONS",
        "flood-frequency",
        lambda v: str(v),
        pending=True,
    ),
    Threshold(
        "S1_WATER_THRESHOLD_DB",
        "flood-frequency",
        lambda v: [f"{v:g} dB", f"{v:g}dB"],
        pending=True,
    ),
    # repr, not :g — six significant figures would let 30.6399 pass for 30.63993.
    Threshold("S1_EDGE_MIN_ANGLE", "flood-frequency", repr, pending=True),
    Threshold("S1_EDGE_MAX_ANGLE", "flood-frequency", repr, pending=True),
    # A phrase, not a bare "30m", which any other figure could satisfy while
    # the S1 resolution in the Source table still read 10m.
    Threshold(
        "EXPORT_SCALE_M",
        "flood-frequency",
        lambda v: f"exported at {v} m",
        pending=True,
        note="The table says 10m (S1); the S1 export is 30 m.",
    ),
    Threshold(
        "PERMANENT_WATER_MAX_OCCURRENCE",
        "flood-frequency",
        lambda v: f"{v}% occurrence",
        pending=True,
        note="The JRC occurrence at which a pixel is masked as permanent water.",
    ),
    Threshold(
        "OVERVIEW_MIN_VALID_FRACTION",
        "flood-frequency",
        lambda v: f"{v:.0%} of its footprint",
        pending=True,
        note="How much of a zoomed-out tile pixel must be observed for it to be drawn.",
    ),
    # --- population exposure -----------------------------------------------
    Threshold("EXPOSURE_THRESHOLD", "population-exposure", lambda v: f"{v:.0%}"),
    Threshold(
        "EXPOSURE_SENSITIVITY",
        "population-exposure",
        lambda v: [f"{x:.0%}" for x in v],
    ),
    # --- terrain -----------------------------------------------------------
    Threshold("HAND_ACCUMULATION_THRESHOLD", "terrain-susceptibility", lambda v: f"{v:,} cells"),
    Threshold("HAND_SENSITIVITY", "terrain-susceptibility",
              lambda v: [f"| {x:,} cells |" for x in v]),
    Threshold("HAND_BRIDGE_CELLS", "terrain-susceptibility", lambda v: f"{v} cells"),
    Threshold("HAND_MAX_M", "terrain-susceptibility",
              lambda v: [f"more than {v} m above its stream", f"**{v} m above its stream**"]),
    Threshold("HAND_STEP_M", "terrain-susceptibility", lambda v: f"rounded to {v:g} m"),
    Threshold("OVERVIEW_MIN_VALID_FRACTION", "terrain-susceptibility",
              lambda v: f"{v:.0%} of its footprint"),
    # --- vegetation --------------------------------------------------------
    Threshold("NDVI_FIRST_YEAR", "vegetation-anomaly", lambda v: f"since {v}"),
    Threshold("NDVI_MIN_EARLIER_YEARS", "vegetation-anomaly", lambda v: f"{v} earlier years"),
    Threshold("NDVI_MIN_CLEAR_VIEWS", "vegetation-anomaly", lambda v: f"{v} clear views"),
    Threshold("NDVI_MAX_WATER_FREQUENCY", "vegetation-anomaly",
              lambda v: f"{v:.0%} of its clear views"),
    Threshold("NDVI_MIN_MONTH_COVER", "vegetation-anomaly",
              lambda v: f"{v:.0%} of the country"),
    Threshold("NDVI_PIXEL_M", "vegetation-anomaly", lambda v: f"one of {v} m"),
    Threshold("OVERVIEW_MIN_VALID_FRACTION", "vegetation-anomaly",
              lambda v: f"{v:.0%} of its footprint"),
]

IDS = [f"{t.doc}-{t.name}" for t in THRESHOLDS]


def read_doc(slug: str) -> str:
    path = DOCS / f"{slug}.md"
    assert path.exists(), f"docs/methods/{slug}.md does not exist"
    return path.read_text()


@pytest.mark.parametrize("t", THRESHOLDS, ids=IDS)
def test_threshold_is_written_down(t: Threshold):
    # A line may end anywhere in the sentence.
    doc = " ".join(read_doc(t.doc).split())
    missing = [s for s in t.expected_strings if s not in doc]

    if t.pending:
        # Not yet due — but only because the section that owes it is still
        # explicitly unfinished. Lose the marker without writing the numbers
        # and this stops being a free pass.
        assert TO_BE_WRITTEN in doc, (
            f"docs/methods/{t.doc}.md no longer says {TO_BE_WRITTEN!r}, so "
            f"{t.name} = {t.value!r} must now appear in it "
            f"(looked for {t.expected_strings!r}). {t.note}"
        )
        pytest.xfail(f"{t.doc}.md section still {TO_BE_WRITTEN}. {t.note}".strip())

    assert not missing, (
        f"{t.name} = {t.value!r} does not appear in docs/methods/{t.doc}.md "
        f"(looked for {missing!r}). config.py: divergence between the two is "
        f"how a dataset quietly becomes a lie."
    )


def test_every_config_threshold_is_registered():
    """A new threshold in config.py must be added to THRESHOLDS above.

    Otherwise the check quietly stops covering the thing it was written for.
    """
    documented = {t.name for t in THRESHOLDS}
    # Constants that are not thresholds: geography, output plumbing, anything
    # read from the environment, and operational settings, which decide when
    # and how a run happens but never what a pixel says.
    not_a_threshold = {
        "BBOX", "CENTER", "ISO3", "EPSG", "FREETOWN_BBOX",
        "SCHEMA_VERSION", "R2_BUCKET", "R2_ENDPOINT", "CDN_BASE", "GEE_PROJECT",
        "GCS_STAGING_BUCKET", "EXPORT_NODATA",
        "ROOT", "OUT", "DATA", "MANIFEST",
        "FLOOD_ALGORITHM_VERSION", "RASTER_PACKAGER_VERSION", "EXPORT_FILE_DIM",
        "NDVI_ALGORITHM_VERSION", "HAND_ALGORITHM_VERSION", "WOFS_ALGORITHM_VERSION",
        "RAINS_ALGORITHM_VERSION", "RAINS_COUNT_VERSION",
        "RAINS_LATE_DAYS", "RAINS_MAX_UNSEEN",
        "S1_INGEST_LAG_DAYS", "EXPORT_MAX_HOURS", "EXPORT_MAX_ATTEMPTS",
        "EXPORT_MIN_VALID_FRACTION", "STAGING_LIFECYCLE_DAYS", "STALE_AFTER_DAYS",
        "NEWEST_MONTH_MAX_AGE_DAYS", "TILE_MIN_ZOOM", "MAX_ARTEFACT_BYTES", "R2_KEEP_PREVIOUS",
        "DATA_LICENCE", "REPO_URL", "WORK", "HANDOFF",
    }
    actual = {
        n for n in dir(C)
        if n.isupper() and not n.startswith("_")
    }
    unregistered = actual - documented - not_a_threshold
    assert not unregistered, (
        f"new constants in config.py are not covered by the doc check: "
        f"{sorted(unregistered)}. Add them to THRESHOLDS, or to not_a_threshold "
        f"if they are not a published parameter."
    )


@pytest.mark.parametrize("language", ["en", "kri"])
def test_the_words_beside_low_grounds_legend_have_its_limit(language: str):
    """The top of the legend and the ground without a colour are the same
    number, HAND_MAX_M, and the words are typed by hand, twice."""
    manifest = json.loads((C.DATA / "manifest.json").read_text())
    [layer] = [l for l in manifest["layers"] if l["id"] == "terrain-susceptibility"]
    assert layer["domain"] == [0, C.HAND_MAX_M]
    for end in ("high", "blank"):
        words = layer["legend"][end][language]
        assert set(re.findall(r"\b(\d+) m\b", words)) == {str(C.HAND_MAX_M)}, (end, words)


def test_what_is_left_out_is_freetown():
    """Said here in words. The table above only looks for the districts that are in
    the setting, so with none in it there would be nothing to look for, and the city
    would be back on the map. The Pages workflow runs this before it makes a layer."""
    assert names(C.WOFS_LEFT_OUT) == ["Western Area Urban"]


def test_where_water_has_been_seen_does_not_call_itself_a_flood_map():
    """docs/flood-check.md, choice C: the word is in neither the name nor the
    legend. The blurb and the words about the gaps may say what is missing."""
    manifest = json.loads((C.DATA / "manifest.json").read_text())
    [layer] = [l for l in manifest["layers"] if l["id"] == "water-seen"]
    shown = [layer["id"], layer["title"], layer["unit"],
             *(layer["legend"][k] for k in ("low", "high", "note", "unknown"))]
    assert "flood" not in json.dumps(shown).lower()
    # And both say that the towns are blank, in each language. The word alone would prove
    # nothing: they also name the towns whose floods are missing.
    blurb, blank = layer["blurb"], layer["legend"]["blank"]
    assert "Towns are left blank" in blurb["en"]
    assert re.search(r"\btowns and larger villages\b[^.]*\bare left blank", blank["en"])
    for words in (blurb, blank):
        assert "lɛf di tɔŋ dɛn" in words["kri"]


def test_nor_does_under_water_in_the_rains():
    """docs/radar-check.md, choice C, says the same of this one. And what most goes missing
    is told where the number is, or behind "Not known" beside it."""
    manifest = json.loads((C.DATA / "manifest.json").read_text())
    [layer] = [l for l in manifest["layers"] if l["id"] == "water-in-rains"]
    shown = [layer["id"], layer["title"], layer["unit"],
             *(layer["legend"][k] for k in ("low", "high", "note", "unknown"))]
    assert "flood" not in json.dumps(shown).lower()
    blurb, blank = layer["blurb"], layer["legend"]["blank"]
    assert "Towns are left blank" in blurb["en"]
    assert re.search(r"\bTowns\b[^.]*\bare left blank", blank["en"])
    for words in (blurb, blank):
        assert "lɛf di tɔŋ dɛn" in words["kri"]
    for hidden, krio in (("standing rice", "rɛs"), ("tall grass", "gras"), ("trees", "tik")):
        assert hidden in blank["en"] and krio in blank["kri"], hidden


def test_its_words_have_the_numbers_of_the_settings():
    """They are typed by hand, twice, and a season more or less would make them wrong."""
    manifest = json.loads((C.DATA / "manifest.json").read_text())
    [layer] = [l for l in manifest["layers"] if l["id"] == "water-in-rains"]
    blurb, legend, seasons = layer["blurb"], layer["legend"], C.RAINS_SEASONS
    assert layer["domain"] == [1, seasons]
    assert f"last {WORDS[seasons]} rainy seasons, July to November" in blurb["en"]
    assert C.RAINS_MONTHS == (7, 11) and "July to November" in layer["unit"]
    assert C.RAINS_WET_PASSES == 2 and "at least twice" in blurb["en"]
    assert legend["high"]["en"] == f"All {WORDS[seasons]} seasons"
    assert f"within {WORDS[C.RAINS_APART_DAYS]} days" in legend["blank"]["en"]
    assert f"the {C.RAINS_SHORE_M} m beside them" in legend["blank"]["en"]
    for number, words in ((seasons, blurb), (seasons, legend["high"]),
                          (C.RAINS_APART_DAYS, legend["blank"]),
                          (C.RAINS_SHORE_M, legend["blank"])):
        assert re.search(rf"\b{number}\b", words["kri"]), (number, words["kri"])


def test_the_top_of_its_legend_is_the_line_for_permanent_water():
    manifest = json.loads((C.DATA / "manifest.json").read_text())
    [layer] = [l for l in manifest["layers"] if l["id"] == "water-seen"]
    assert layer["domain"] == [0, 100 * C.WOFS_PERMANENT_WATER]
    assert C.WOFS_PERMANENT_WATER == 0.5, "the legend says in words: wet in half or more"


@pytest.mark.parametrize("slug", sorted({t.doc for t in THRESHOLDS}))
def test_methods_page_has_the_required_sections(slug: str):
    """docs/methods/README.md lists six sections every page must have. Two of
    the six pages are still incomplete (ROADMAP 8.4), so this checks the ones
    that are structural rather than editorial."""
    doc = read_doc(slug)
    assert doc.startswith("# "), f"{slug}.md has no title"
    for section in ("## The question", "## Source", "## Known failure modes"):
        assert section in doc, f"docs/methods/{slug}.md is missing '{section}'"
