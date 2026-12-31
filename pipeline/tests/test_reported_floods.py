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
    "homes", "shops", "market", "school", "hospital", "health-centre", "church", "mosque",
    "offices", "port", "streets", "river", "cut-off",
]
WHEN = ({"day"}, {"reported"}, {"month"}, {"from", "to"})

#: Every key that is read. One that is misspelt would be passed over, and the site
#: would say of the flood that no more is known.
OF_A_PLACE = {
    "id", "name", "town", "district", "lng", "lat", "position", "note", "ref", "search", "floods",
}
#: What a place on the map cannot be without.
ALWAYS = OF_A_PLACE - {"town", "note", "search"}
OF_ONE_ON_NO_MAP = {"name", "town", "why", "floods"}
OF_A_FLOOD = {
    "day", "reported", "month", "from", "to", "where", "where_kri", "flooded", "sources",
}

#: The studies and appeals that come months or years after a flood. News comes within days,
#: so a longer gap is a mistyped year.
LOOKING_BACK = {
    "wb-2017-10-18", "wb-2018-09-27", "rc-2020-02-18", "sl-2021-08-14", "wb-2022-07-20",
}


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
    # Whoever has the file or the table has nothing else to go by.
    assert "No person has checked it yet" in floods["note"]
    # The day on which the whole list was last compared with its reports. A flood that is
    # added later does not change it.
    assert dt.date.fromisoformat(floods["checked"]) <= dt.date.today()


def test_it_has_no_key_that_nobody_reads(floods, entries):
    for p in floods["places"]:
        assert set(p) <= OF_A_PLACE, (p["name"], set(p) - OF_A_PLACE)
        assert set(p) >= ALWAYS, (p["name"], "has no", ALWAYS - set(p))
    for p in floods["not_on_map"]:
        assert set(p) <= OF_ONE_ON_NO_MAP, (p["name"], set(p) - OF_ONE_ON_NO_MAP)
    for name, f in entries:
        assert set(f) <= OF_A_FLOOD, (name, set(f) - OF_A_FLOOD)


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
    objects = {p["osm"]: key for key, p in searched.items() if "osm" in p}
    for p in floods["places"]:
        same = searched.get(p.get("search", p["id"]))
        # What OpenStreetMap has as one place is one here, whatever it is called.
        assert same or p["ref"] not in objects, (
            f'{p["id"]}: the search box has this place. Add "search": "{objects[p["ref"]]}"'
        )
        if "search" in p:
            assert same, f'{p["id"]}: the search box has no {p["search"]}'
            assert p["id"] not in searched, f'{p["id"]}: this id is the search box\'s already'
        if same:
            km = distance_km((p["lng"], p["lat"]), (same["lng"], same["lat"]))
            # One object has one position. From OCHA's list it is the middle of a section,
            # and Kailahun's mark is at its market, 1.9 km from the name on the map.
            far = 0.05 if same.get("osm") == p["ref"] else 2
            assert km < far, f"{p['id']} is {km:.1f} km from where the search box has it"
            assert same["district"] == p["district"], p["id"]


def test_a_place_in_a_town_names_one_that_there_is(floods, searched):
    towns = {p["name"] for p in searched.values()}
    for p in floods["places"] + floods["not_on_map"]:
        assert p.get("town", "Freetown") in towns, (p["name"], p["town"])
        # The district of the city itself. Its suburbs are in the next one.
        if p.get("district") == "SL0402":
            assert p.get("town") == "Freetown", p["name"]


def test_every_flood_has_one_date_that_can_be(floods, entries):
    for name, f in entries:
        assert set(f) & {"day", "reported", "month", "from", "to"} in WHEN, (name, f)
        first, last = first_and_last(f)
        reports = [dt.date.fromisoformat(floods["sources"][s]["date"]) for s in f["sources"]]
        assert max(reports) <= dt.date.today(), (name, f, "has a report that is still to come")
        # Of a month that is not over there may be a report already.
        assert min(reports) >= (first or last), (name, f, "is reported before it was")
        assert "month" in f or last <= max(reports), (name, f, "ends after its last report")
        if "from" in f:
            assert first < last, (name, f)
        late = (min(reports) - last).days
        assert late <= 60 or LOOKING_BACK & set(f["sources"]), (
            f"{name}, {f}: the first report is {late} days later. Is the year right? One that "
            "looks back, such as a study, goes into LOOKING_BACK"
        )
        if "reported" in f:
            assert last in reports, (name, f, "`reported` is the day of the report")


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
        assert ("where_kri" in f) == bool(small.search(f.get("where", ""))), (
            f"{name}, {f}: `where` needs `where_kri` when there is more in it than names, and only "
            "then"
        )


def test_every_report_is_named_and_linked_and_used(floods, entries):
    used = {s for _, f in entries for s in f["sources"]}
    assert used == set(floods["sources"])
    urls = [s["url"] for s in floods["sources"].values()]
    assert len(set(urls)) == len(urls)
    for i, s in floods["sources"].items():
        assert set(s) == {"by", "date", "url"}, i  # no headline: many name the dead
        # An article, and not the front page of a newspaper.
        assert re.fullmatch(r"https://[^/\s]+/\S{4,}", s["url"]), i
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
    """If this fails after an entry was added, the page needs the new figure."""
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
        # Its floods are in the brackets behind it.
        in_brackets = page.split(f"**{p['name']}**")[1].split("(", 1)[1].split(")")[0]
        there = set(re.split(" and |, ", in_brackets))
        assert there == {in_short(f) for f in p["floods"]}, (p["name"], in_brackets)
    day = dt.date.fromisoformat(floods["checked"])
    assert f"{day.day} {day:%B %Y}" in page

    def in_words(some):
        return f"{', '.join(some[:-1])} and {some[-1]}"

    years = {d.year for _, f in entries for d in first_and_last(f) if d}
    early = sum(first_and_last(f)[1].year < 2014 for _, f in entries)
    by_one = sum(len({floods["sources"][s]["by"] for s in f["sources"]}) == 1 for _, f in entries)
    in_freetown = sum(p.get("town") == "Freetown" for p in floods["places"])
    most = max(floods["places"], key=lambda p: len(p["floods"]))
    # A share is rounded to the parts that it is given in: the five of "five in six".
    says = {
        f"| Years | {min(years)} to {max(years)}.": True,
        f"Before 2014 there are {NUMBERS[early]} floods": True,
        "For five floods in six we have one publisher only": round(6 * by_one / len(entries)) == 5,
        "Three in five of the reports are by one news site": (
            round(5 * reports["Sierraloaded"] / reports.total()) == 3
        ),
        "Freetown has three quarters of the places": (
            round(4 * in_freetown / len(floods["places"])) == 3
        ),
        "Kroo Bay has the most": most["name"] == "Kroo Bay",
    }
    for sentence, so in says.items():
        assert sentence in page and so, sentence

    # What it says that the list has nothing of.
    empty = [str(y) for y in range(min(years), max(years)) if y not in years]
    assert f"{in_words(empty)} have no entry" in page
    units = json.loads((root / "data" / "sle-adm2.geojson").read_text(encoding="utf-8"))
    there = {p["district"] for p in floods["places"]}
    names = [u["properties"] for u in units["features"]]
    none = sorted(u["name"] for u in names if u["pcode"] not in there)
    many = NUMBERS[len(none)].capitalize()
    assert f"**{many} districts have no place in the list:** {in_words(none)}." in page


def in_short(f):
    """When a flood was, as that page has it: "15–16 September 2015"."""
    first, last = first_and_last(f)
    if "month" in f:
        return f"{last:%B %Y}"
    day = f"{last.day} {last:%B %Y}"
    if "from" not in f:
        return day
    return f"{first.day}{'' if first.month == last.month else f' {first:%B}'}–{day}"


NUMBERS = [
    "no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve",
]

POSITIONS = {
    "place": r"\*\*The place\*\*",
    "road": r"\*\*Along a road\*\*",
    "town": r"\*\*In a town\*\*",
}
