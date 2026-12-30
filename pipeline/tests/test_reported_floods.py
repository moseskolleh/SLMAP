"""data/reported-floods.json: the floods in towns that reports name.

The file is kept by hand, so what a program would do right each time is
checked here: a day that is a day, a link that is there, a place in its own
district. Whether an entry says what its report says, no test can tell. The
rules for that are in docs/methods/reported-floods.md.
"""
import datetime as dt
import json
import re
from collections import Counter

import pytest
from places.geometry import Locator, distance_km

FLOODED = [
    "homes", "shops", "market", "school", "hospital", "church", "mosque", "offices", "port",
    "streets", "river", "cut-off",
]
WHEN = ({"day"}, {"reported"}, {"month"}, {"from", "to"})


@pytest.fixture(scope="module")
def floods(root):
    return json.loads((root / "data" / "reported-floods.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def entries(floods):
    """Every flood with the name of its place, and those of places on no map."""
    return [
        (p["name"], f) for p in floods["places"] + floods["not_on_map"] for f in p["floods"]
    ]


@pytest.fixture(scope="module")
def searched(root):
    """The places the search box knows, by the id a link may carry."""
    known = {}
    for name in ("osm", "freetown"):
        table = json.loads((root / "data" / f"places-{name}.json").read_text(encoding="utf-8"))
        for row in table["places"]:
            p = dict(zip(table["columns"], row, strict=False))
            known[p.get("id") or p["osm"]] = p
    return known


def first_and_last(f):
    """The first and the last day on which the flood can have been. A report
    that does not say when leaves the first one open."""
    if "month" in f:
        first = dt.date.fromisoformat(f"{f['month']}-01")
        return first, (first + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)
    last = f.get("day") or f.get("reported") or f["to"]
    first = f.get("day") or f.get("from")
    return first and dt.date.fromisoformat(first), dt.date.fromisoformat(last)


def test_the_file_says_what_it_is(floods):
    assert floods["licence"] == "ODbL-1.0"
    assert "OpenStreetMap" in floods["attribution"]
    assert "may flood too" in floods["note"] and "warning" in floods["note"]
    assert dt.date.fromisoformat(floods["checked"])


def test_every_place_has_an_id_of_its_own(floods):
    ids = [p["id"] for p in floods["places"]]
    assert [i for i, n in Counter(ids).items() if n > 1] == []
    for i in ids:
        assert re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", i), i
    names = [(p["name"], p.get("town")) for p in floods["places"] + floods["not_on_map"]]
    assert [n for n, k in Counter(names).items() if k > 1] == []


def test_every_place_is_in_the_district_it_is_listed_under(floods, root):
    districts = json.loads((root / "data" / "sle-adm2.geojson").read_text())["features"]
    locator = Locator(districts)
    for p in floods["places"]:
        at = (p["lng"], p["lat"])
        assert (locator.find(at) or locator.nearest(at, 1.0)) == p["district"], p["name"]
        assert p["position"] in ("place", "road", "town"), p["name"]
        # The object in OpenStreetMap, or the section of OCHA's boundaries.
        assert re.fullmatch(r"[nw]\d+|SL\d{8}", p["ref"]), p["name"]
    for p in floods["not_on_map"]:
        assert not {"lng", "lat", "id"} & set(p), p["name"]


def test_a_place_that_the_search_box_knows_too_is_the_same_place(floods, searched):
    """With the marks on, a search for one opens the other."""
    for p in floods["places"]:
        same = searched.get(p.get("search", p["id"]))
        if "search" in p:
            assert same, p["id"]
            assert p["id"] not in searched, p["id"]
        if same:
            km = distance_km((p["lng"], p["lat"]), (same["lng"], same["lat"]))
            # Kailahun's mark is at its market, 1.9 km from the name on the map.
            assert km < 2, f"{p['id']} is {km:.1f} km from where the search box has it"
            assert same["district"] == p["district"], p["id"]


def test_every_flood_has_one_date_that_can_be(floods, entries):
    checked = dt.date.fromisoformat(floods["checked"])
    for name, f in entries:
        assert set(f) & {"day", "reported", "month", "from", "to"} in WHEN, (name, f)
        first, last = first_and_last(f)
        assert last <= checked, (name, f)
        if "from" in f:
            assert first < last, (name, f)
        # Nobody reports a flood before it happens.
        reports = [dt.date.fromisoformat(floods["sources"][s]["date"]) for s in f["sources"]]
        assert min(reports) >= (first or last), (name, f)
        if "reported" in f:
            assert last in reports, (name, f)


def test_the_newest_flood_of_a_place_comes_first_and_none_comes_twice(floods):
    for p in floods["places"] + floods["not_on_map"]:
        days = [first_and_last(f)[1] for f in p["floods"]]
        assert days == sorted(days, reverse=True), p["name"]
        same = [(first_and_last(f), f.get("where")) for f in p["floods"]]
        assert len(set(same)) == len(same), p["name"]


def test_what_was_flooded_is_in_the_words_the_site_has(entries):
    for name, f in entries:
        said = f.get("flooded", [])
        assert set(said) <= set(FLOODED), (name, said)
        assert len(set(said)) == len(said), (name, said)
        assert "flooded" not in f or said, name
        # The site prints it after "Where:" and puts the full stop there.
        assert not f.get("where", "").endswith("."), (name, f["where"])


def test_a_part_of_a_place_that_is_more_than_a_name_is_in_krio_too(entries):
    small = re.compile(r"\b(a|the|of|from|off|along|around|before|by|near|at|in|under)\b")
    for name, f in entries:
        assert ("where_kri" in f) == bool(small.search(f.get("where", ""))), (name, f)


def test_every_report_is_named_and_linked_and_used(floods, entries):
    used = {s for _, f in entries for s in f["sources"]}
    assert used == set(floods["sources"])
    urls = [s["url"] for s in floods["sources"].values()]
    assert len(set(urls)) == len(urls)
    for i, s in floods["sources"].items():
        assert set(s) == {"by", "date", "url"}, i  # no headline: many name the dead
        assert s["url"].startswith("https://"), i
        assert dt.date.fromisoformat(s["date"]), i
    for name, f in entries:
        assert f["sources"] and len(set(f["sources"])) == len(f["sources"]), name


def test_nothing_in_the_file_is_about_people(floods):
    text = json.dumps(
        [floods["places"], floods["not_on_map"]], ensure_ascii=False
    )
    text = re.sub(r'"sources": \[[^\]]*\]', "", text)
    assert not re.search(r"(?i)\b(dead|died|killed|deaths?|bod(y|ies)|victims?|missing)\b", text)


def test_the_methods_page_says_what_the_file_holds(floods, entries, root):
    page = " ".join(
        (root / "docs/methods/reported-floods.md").read_text(encoding="utf-8").split()
    )
    by_position = Counter(p["position"] for p in floods["places"])
    # A table row to a publisher, with its reports and the floods they name.
    reports = Counter(s["by"] for s in floods["sources"].values())
    named = Counter(
        by for _, f in entries for by in {floods["sources"][s]["by"] for s in f["sources"]}
    )
    for by, n in reports.items():
        assert f"| {by} | {n} | {named[by]} |" in page, (by, n, named[by])
    for position, n in by_position.items():
        assert re.search(rf"{POSITIONS[position]}[^|]*\|[^|]*\| {n} \|", page), (position, n)
    for p in floods["not_on_map"]:
        assert f"**{p['name']}**" in page, p["name"]
    day = dt.date.fromisoformat(floods["checked"])
    assert f"{day.day} {day:%B %Y}" in page


POSITIONS = {
    "place": r"\*\*The place\*\*",
    "road": r"\*\*Along a road\*\*",
    "town": r"\*\*In a town\*\*",
}
