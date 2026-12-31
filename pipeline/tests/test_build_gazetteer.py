"""The gazetteer builder, and the two files it wrote. ROADMAP 2.5.

Nothing here touches the network. The first half runs the builder's parts on
small synthetic inputs. The second half reads the committed files, because what
readers search is those, not the code that made them.
"""
import io
import json
import re
import zipfile
from collections import Counter

import places.build_gazetteer as bg
import pytest
from places.geometry import Locator, distance_km, representative_point


def square(w, s, e, n):
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def unit(pcode, geom):
    return {"type": "Feature", "properties": {"pcode": pcode, "name": pcode}, "geometry": geom}


# --- geometry ---------------------------------------------------------------


def test_the_representative_point_of_a_plain_shape_is_its_centre():
    assert representative_point(square(-12, 8, -11, 9)) == pytest.approx((-11.5, 8.5))


def test_the_representative_point_is_inside_even_when_the_centre_is_not():
    """A horseshoe: the centroid falls in the gap."""
    horseshoe = {"type": "Polygon", "coordinates": [[
        [0, 0], [10, 0], [10, 10], [9, 10], [9, 1], [1, 1], [1, 10], [0, 10], [0, 0],
    ]]}
    p = representative_point(horseshoe)
    assert Locator([unit("U", horseshoe)]).find(p) == "U"


def test_the_representative_point_avoids_a_hole():
    ring = {"type": "Polygon", "coordinates": [
        square(0, 0, 10, 10)["coordinates"][0], square(3, 3, 7, 7)["coordinates"][0],
    ]}
    p = representative_point(ring)
    assert Locator([unit("U", ring)]).find(p) == "U"


def test_the_representative_point_is_in_the_largest_part():
    parts = {"type": "MultiPolygon", "coordinates": [
        square(0, 0, 1, 1)["coordinates"], square(5, 5, 9, 9)["coordinates"],
    ]}
    assert representative_point(parts) == pytest.approx((7, 7))


def test_a_point_is_found_in_the_unit_that_holds_it():
    loc = Locator([unit("WEST", square(-13, 8, -12, 9)), unit("EAST", square(-12, 8, -11, 9))])
    assert loc.find((-12.5, 8.5)) == "WEST"
    assert loc.find((-11.5, 8.5)) == "EAST"
    assert loc.find((-10.5, 8.5)) is None


def test_a_hole_is_not_inside():
    ring = {"type": "Polygon", "coordinates": [
        square(-13, 8, -12, 9)["coordinates"][0],
        square(-12.6, 8.4, -12.4, 8.6)["coordinates"][0],
    ]}
    loc = Locator([unit("U", ring)])
    assert loc.find((-12.5, 8.5)) is None
    assert loc.find((-12.9, 8.5)) == "U"


def test_a_point_just_off_the_coast_goes_to_the_nearest_unit_and_no_further():
    loc = Locator([unit("U", square(-13, 8, -12, 9))])
    just_off = (-13.005, 8.5)  # about 550 m out
    assert loc.find(just_off) is None
    assert loc.nearest(just_off, 1.0) == "U"
    assert loc.nearest(just_off, 0.3) is None


# --- names ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b"),
    [("Kroo Bay", "krooBay"), ("Susan's Bay", "Susans Bay"), ("Lungi-Town", "Lungi Town"),
     ("Pétifu", "Petifu")],
)
def test_the_same_name_spelled_two_ways_has_one_key(a, b):
    assert bg.key(a) == bg.key(b)


@pytest.mark.parametrize("name", [None, "", "   ", "12", "Kondebu (abandoned)"])
def test_things_that_are_not_names_are_dropped(name):
    assert bg.clean(name) is None


def test_a_name_with_a_number_in_it_is_a_name():
    assert bg.clean(" Mile  91 ") == "Mile 91"


# --- settlements ------------------------------------------------------------


def osm(ref, name, place, lng, lat, **extra):
    return {
        "type": "Feature",
        "properties": {"id": ref, "name": name, "place": place, **extra},
        "geometry": {"type": "Point", "coordinates": [lng, lat]},
    }


#: One district standing for the country, and Freetown's box inside another.
DISTRICTS = Locator([
    unit("SL0402", square(-13.32, 8.32, -13.0, 8.6)),
    unit("SL0301", square(-13.0, 7.0, -11.0, 9.0)),
])


def built(*features, ours=()):
    return bg.settlements(list(features), DISTRICTS.find, list(ours))


def test_the_district_comes_from_the_position_not_from_the_export():
    """The export's own p-codes are from whatever boundary file it was cut
    with. Ours has to be the one everything else here joins on."""
    places, _ = built(osm("node/1", "Bumpe", "town", -11.9, 7.9, adm2_pcode="SL9999"))
    assert places[0]["district"] == "SL0301"


def test_a_house_is_not_a_settlement():
    places, _ = built(osm("node/1", "Mr Kamara", "isolated_dwelling", -11.9, 7.9))
    assert places == []


def test_a_place_mapped_twice_is_listed_once_under_its_larger_kind():
    places, dropped = built(
        osm("node/1", "Giehun", "hamlet", -11.900, 7.900),
        osm("node/2", "Giehun", "village", -11.903, 7.902),
    )
    assert [(p["osm"], p["kind"]) for p in places] == [("node/2", "village")]
    assert dropped["mapped twice"] == 1


def test_two_places_with_one_name_are_both_kept():
    places, _ = built(
        osm("node/1", "Nyandehun", "hamlet", -11.9, 7.9),
        osm("node/2", "Nyandehun", "hamlet", -11.8, 7.9),
    )
    assert len(places) == 2


def test_which_duplicate_survives_does_not_depend_on_the_order_of_the_export():
    a = osm("node/7", "Petema", "hamlet", -11.9, 7.9)
    b = osm("node/3", "Petema", "hamlet", -11.9, 7.9)
    assert built(a, b)[0] == built(b, a)[0]


def test_a_place_in_no_district_is_left_out():
    places, dropped = built(osm("node/1", "Conakry", "city", -13.7, 9.5))
    assert places == []
    assert dropped["outside every district"] == 1


def test_a_part_of_freetown_is_a_neighbourhood_whatever_the_mapper_called_it():
    places, _ = built(
        osm("node/1", "Samura Town", "town", -13.177, 8.441),
        osm("node/2", "Kissi Camp", "hamlet", -13.062, 8.546),  # Tasso Island
    )
    assert {p["name"]: p["kind"] for p in places} == {
        "Samura Town": "neighbourhood", "Kissi Camp": "hamlet",
    }


def test_a_town_is_listed_by_what_people_call_it():
    """Someone who types Lungi wants the town with the airport, which is mapped
    as "Lungi-Town", and not a hamlet that is mapped as plain "Lungi"."""
    places, _ = built(
        osm("node/1", "Lungi-Town", "town", -12.9, 8.6),
        osm("node/2", "Allen Town", "town", -13.16, 8.41),
    )
    assert {p["name"]: p["also"] for p in places} == {"Allen Town": [], "Lungi": ["Lungi-Town"]}


def test_our_freetown_entry_wins_over_a_mapped_one():
    ours = [{"id": "lumley", "name": "Lumley", "also": [], "lng": -13.2676, "lat": 8.4588}]
    places, dropped = built(osm("node/1", "LUMLEY", "hamlet", -13.27, 8.45), ours=ours)
    assert places == []
    assert dropped["in the Freetown file"] == 1


def test_towns_get_a_word_and_villages_get_their_openstreetmap_id():
    places, _ = built(
        osm("node/11", "Mile 91", "town", -12.2, 8.4),
        osm("node/12", "Nyandehun", "village", -11.9, 7.9),
        osm("way/13", "Baoma", "town", -11.5, 8.2),
        osm("node/14", "Baoma", "town", -11.5, 7.2),
    )
    ids = {p["osm"]: p["id"] for p in places}
    assert ids["node/11"] == "mile-91"
    assert ids["node/12"] == "n12"
    assert {ids["way/13"], ids["node/14"]} == {"baoma", "baoma-n14"}


# --- refusing a bad build ----------------------------------------------------


NAMES = {"SL0301": "Bo"}


def good() -> tuple[list[dict], list[dict]]:
    """The smallest build validate() accepts."""
    osm_places = [
        {"id": f"n{i}", "name": f"P{i}", "kind": "hamlet", "district": "SL0301"}
        for i in range(bg.MIN_PLACES)
    ]
    ours = [
        {"id": i, "name": i, "kind": "city", "district": "SL0301"} for i in sorted(bg.REQUIRED_IDS)
    ]
    return osm_places, ours


def test_a_good_build_has_no_problems():
    assert bg.validate(*good(), NAMES) == []


def test_a_truncated_export_is_refused():
    osm_places, ours = good()
    assert any("only 10 places" in p for p in bg.validate(osm_places[:10], ours, NAMES))


def test_dropping_an_id_that_links_already_use_is_refused():
    osm_places, ours = good()
    ours = [p for p in ours if p["id"] != "kroo-bay"]
    assert any("kroo-bay" in p for p in bg.validate(osm_places, ours, NAMES))


def test_an_id_used_twice_is_refused():
    osm_places, ours = good()
    osm_places[0]["id"] = "bo"
    assert any("used twice" in p for p in bg.validate(osm_places, ours, NAMES))


def test_a_district_with_no_town_is_refused():
    """The defect this file exists to end: two districts nobody could search."""
    problems = bg.validate(*good(), {**NAMES, "SL0206": "Falaba"})
    assert any("no city or town in ['Falaba']" in p for p in problems)


def test_something_that_is_not_the_export_is_refused():
    with pytest.raises(RuntimeError, match="not laid out as expected"):
        bg.read_osm(b"<html>an error page from a proxy</html>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("other.geojson", "{}")
    with pytest.raises(RuntimeError, match="not laid out as expected"):
        bg.read_osm(buf.getvalue())


def test_a_section_missing_from_cod_ab_is_an_error_not_a_gap():
    with pytest.raises(RuntimeError, match="no section"):
        bg.neighbourhoods({}, DISTRICTS.find)


# --- the committed files -----------------------------------------------------


@pytest.fixture(scope="module")
def osm_json(root):
    return json.loads((root / "data" / "places-osm.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def freetown_json(root):
    return json.loads((root / "data" / "places-freetown.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def district_features(root):
    return json.loads((root / "data" / "sle-adm2.geojson").read_text())["features"]


def rows(gazetteer):
    """The rows as dicts, however short each one is."""
    return [
        dict(zip(gazetteer["columns"], r, strict=False)) for r in gazetteer["places"]
    ]


def test_every_place_is_inside_the_district_it_is_listed_under(
    osm_json, freetown_json, district_features
):
    locator = Locator(district_features)
    wrong = [
        (p["name"], p["district"])
        for p in rows(osm_json) + rows(freetown_json)
        if (locator.find((p["lng"], p["lat"]))
            or locator.nearest((p["lng"], p["lat"]), bg.OFFSHORE_KM)) != p["district"]
    ]
    assert wrong == []


def test_every_district_has_a_searchable_town(osm_json, freetown_json, district_features):
    with_town = {
        p["district"] for p in rows(osm_json) + rows(freetown_json) if p["kind"] in ("city", "town")
    }
    assert with_town == {f["properties"]["pcode"] for f in district_features}


def test_every_id_a_shared_link_may_carry_still_exists(osm_json, freetown_json):
    ids = [p.get("id") or p["osm"] for p in rows(osm_json)] + [p["id"] for p in rows(freetown_json)]
    assert len(set(ids)) == len(ids)
    assert set(ids) >= bg.REQUIRED_IDS


def test_each_file_carries_its_own_licence_and_credit(osm_json, freetown_json):
    """The two licences are why there are two files. ODbL is share-alike."""
    assert osm_json["licence"] == "ODbL-1.0"
    assert "OpenStreetMap" in osm_json["attribution"]
    assert freetown_json["licence"] == "CC BY-IGO"
    assert "OCHA" in freetown_json["attribution"]
    for f in (osm_json, freetown_json):
        assert len(f["sha256"]) == 64
        assert f["url"].startswith("https://")


def test_nothing_from_openstreetmap_is_in_the_other_file(freetown_json):
    for p in rows(freetown_json):
        assert "OpenStreetMap" not in p["source"]


def test_no_position_in_freetown_is_a_guess(freetown_json):
    """Culvert's was, and it was 3 km out."""
    for p in rows(freetown_json):
        assert re.match(r"COD-AB level 4, SL\d+$|NGA GEOnet |.+ 2025, https://doi\.org/",
                        p["source"]), p


def test_the_freetown_places_are_in_the_peninsula(freetown_json):
    centre = (-13.2342, 8.49)
    for p in rows(freetown_json):
        assert distance_km(centre, (p["lng"], p["lat"])) < 15, p["name"]


def test_the_methods_page_says_what_the_files_hold(osm_json, freetown_json, root):
    """The page is what a reader is asked to trust, so its numbers are held to
    the files and to the code, like the thresholds in config.py."""
    page = " ".join((root / "docs/methods/places.md").read_text(encoding="utf-8").split())
    n = Counter(p["kind"] for p in rows(osm_json))
    assert (
        f"{sum(n.values()):,} settlements: {n['city']} cities, {n['town']} towns, "
        f"{n['village']:,} villages, {n['hamlet']:,} hamlets and {n['neighbourhood']} "
        "neighbourhoods of Freetown"
    ) in page
    assert f"{len(bg.SECTIONS)} neighbourhoods of Freetown" in page
    assert len(rows(freetown_json)) == len(bg.SECTIONS) + len(bg.POINTS)

    for said in (
        f"up to {bg.OFFSHORE_KM:g} km outside every district",
        f"the same name within {bg.SAME_PLACE_KM:g} km",
        f"the distance is {bg.SAME_NEIGHBOURHOOD_KM:g} km",
        f"to {bg.DECIMALS} decimal places",
        f"fewer than {bg.MIN_PLACES:,} places",
    ):
        assert said in page, f"docs/methods/places.md does not say {said!r}"
