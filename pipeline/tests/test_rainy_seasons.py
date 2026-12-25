"""The counts of the rainy seasons, and that none of them gets lost.

The site is the only place that has them, and a deployment replaces it. So what the site has
goes along first, whatever happens to the rest of the run, there is no deployment when that
cannot be done, and a count gives way only to one that is at least as good.

Light tier: the counting is a stand-in here. geo/test_rainy_seasons_count.py has the real one.
"""
import hashlib
import json
import sys
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import config as C
import pytest
from fakes import FakeWeb, status
from flood import rainy_seasons as S

SITE = "https://salone.test/SLMAP"
INDEX = f"{SITE}/seasons/index.json"
TODAY = date(2026, 12, 22)
NINE = list(range(2018, 2027))
SQUARES = ("N07W012", "N08W014")


@dataclass
class Run:
    #: Whether there was a deployment, and what it had: the list, and the files beside it.
    out: bool
    seasons: dict[int, dict]
    files: dict[str, bytes]
    counted: list[int]
    said: str
    err: str


class Desk:
    """One deployment after the other. The site is what the last one made, and no more."""

    def __init__(self, root: Path, monkeypatch, capsys):
        self.root, self.capsys, self.web, self.runs = root, capsys, FakeWeb(), 0
        #: What the bucket has of each season, by name, and how it answers when asked. A name
        #: ends in the number of the pass, and in an m if that came by in the morning.
        self.bucket = {year: {f"s1_rtc/{square}/{year}/{n}": "a mark"
                              for square in SQUARES for n in range(12)}
                       for year in range(2018, 2031)}
        self.silent = None
        self.way, self.fails, self.counted, self.waited = "the settings of today", {}, [], []
        monkeypatch.setattr(S.web.urllib.request, "urlopen", self.web.urlopen)
        monkeypatch.setattr(S.web.time, "sleep", self.waited.append)
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
        monkeypatch.setattr(S, "way", lambda: self.way)
        monkeypatch.setattr(S, "pictures", self.pictures)
        monkeypatch.setattr(S, "passes", self.passes)
        monkeypatch.setattr(S, "check_passes", lambda every, box: None)
        monkeypatch.setattr(S, "count", lambda store, every, box: [])
        monkeypatch.setattr(S, "check_count", lambda counted, box: None)
        monkeypatch.setattr(S, "write", self.write)

    def pictures(self, store, year, box):
        if self.silent:
            raise self.silent
        return dict(self.bucket[year])

    def passes(self, store, found):
        """One every twelve days, with a picture of each square."""
        by: dict[str, list] = {}
        for name, mark in found.items():
            by.setdefault(name.split("/")[3], []).append((name, mark))
        year = int(next(iter(found)).split("/")[2])
        return [S.Pass(f"{date(year, 7, 1) + timedelta(12 * int(n.rstrip('m')))}T19:00",
                       not n.endswith("m"), S.TRACKS[0].number, tuple(some))
                for n, some in sorted(by.items(), key=lambda one: int(one[0].rstrip("m")))]

    def write(self, path, counted, box, year):
        self.counted.append(year)
        if year in self.fails:
            raise self.fails[year]
        path.write_bytes(f"{year}, {self.way}, {self.bucket[year]}".encode())

    def folder(self, run: int) -> Path:
        return self.root / f"run-{run}" / S.FOLDER

    def deploy(self, today: date = TODAY) -> Run:
        """The two steps of pages.yml. When the first fails there is no deployment. The second
        may break off, and the site goes out with what there is."""
        self.runs, self.counted = self.runs + 1, []
        folder = self.folder(self.runs)
        public = ["--public", str(folder.parent)]
        self.capsys.readouterr()
        self.waited.clear()
        out = S.main(["--site", SITE, "--keep", *public], today) == 0
        if out:
            try:
                assert S.main(public, today) == 0
            finally:
                files = {f.name: f.read_bytes() for f in folder.iterdir()}
                self.web.at = {f"{SITE}/{S.FOLDER}/{name}": body for name, body in files.items()}
        files = {f.name: f.read_bytes() for f in folder.iterdir()}
        said = self.capsys.readouterr()
        return Run(out, S.index_in(folder), files, self.counted, said.out, said.err)


@pytest.fixture
def desk(tmp_path, monkeypatch, capsys):
    return Desk(tmp_path, monkeypatch, capsys)


def assert_whole(run: Run, years=NINE):
    """The list has these seasons, and each file is there and is the one it says."""
    assert sorted(run.seasons) == years
    assert set(run.files) == {S.INDEX} | {one["file"] for one in run.seasons.values()}
    for one in run.seasons.values():
        assert hashlib.sha256(run.files[one["file"]]).hexdigest() == one["sha256"]
        assert len(run.files[one["file"]]) == one["bytes"]


# --- which seasons ---------------------------------------------------------------------


def test_a_season_is_over_two_weeks_after_its_last_month():
    """The pictures come late, by ten days once. The run by the clock of 22 December is the
    first to have them all."""
    assert S.wanted(date(2026, 12, 14))[-1] == 2025
    assert S.wanted(date(2026, 12, 15)) == NINE
    assert S.wanted(date(2027, 12, 8)) == NINE
    assert S.wanted(date(2027, 12, 22)) == list(range(2019, 2028))


def test_the_newest_seasons_in_a_row():
    assert S.newest(NINE) == NINE
    assert S.newest([2017, *NINE]) == NINE
    # One is missing, so the nine before it will do.
    assert S.newest([2017, *NINE[:-2], 2026]) == []
    assert S.newest([2016, 2017, *NINE[:-2], 2026]) == list(range(2016, 2025))
    assert S.newest([]) == []


# --- from one deployment to the next --------------------------------------------------------


def test_the_first_run_counts_them_all_and_the_second_none(desk):
    first = desk.deploy()
    assert_whole(first)
    assert first.counted == NINE[::-1], "the newest first"
    second = desk.deploy()
    assert second.counted == []
    assert second.files == first.files
    assert second.err == ""


def test_what_the_site_has_goes_along_before_anybody_else_is_asked(desk, monkeypatch):
    """The bucket can keep a run waiting until its time is up. The seasons are on the way out
    by then."""
    first = desk.deploy()
    seen = []

    def hangs(store, year, box):
        folder = desk.folder(2)
        seen.append((sorted(S.index_in(folder)), {f.name for f in folder.iterdir()}))
        raise KeyboardInterrupt

    monkeypatch.setattr(S, "pictures", hangs)
    with pytest.raises(KeyboardInterrupt):
        desk.deploy()
    assert seen == [(NINE, set(first.files))]


def test_a_run_that_is_cut_off_leaves_what_it_has_finished(desk):
    """And the next one goes on from there."""
    desk.fails[2023] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        desk.deploy()
    assert sorted(S.index_in(desk.folder(1))) == [2024, 2025, 2026]
    desk.fails.clear()
    second = desk.deploy()
    assert second.counted == [2023, 2022, 2021, 2020, 2019, 2018]
    assert_whole(second)


def test_when_the_bucket_is_silent_the_seasons_go_out_again(desk):
    desk.silent = OSError("the bucket is down")
    nothing = desk.deploy()
    assert_whole(nothing, [])
    assert "so nothing is counted. OSError: the bucket is down" in nothing.err
    desk.silent = None
    first = desk.deploy()
    desk.silent = OSError("the bucket is down")
    second = desk.deploy()
    assert second.files == first.files
    assert "so the counts stay as they are. OSError: the bucket is down" in second.err


def test_without_its_packages_the_seasons_go_out_again(desk, monkeypatch):
    """The install can fail, and the workflow goes on without it."""
    first = desk.deploy()
    monkeypatch.undo()
    monkeypatch.setattr(S.web.urllib.request, "urlopen", desk.web.urlopen)
    for name in ("numpy", "rasterio", "rasterio.features"):
        monkeypatch.setitem(sys.modules, name, None)
    assert desk.deploy().files == first.files


def test_one_season_that_cannot_be_counted_does_not_hold_up_the_others(desk):
    desk.fails[2025] = ValueError("half of it is not there")
    run = desk.deploy()
    assert_whole(run, [y for y in NINE if y != 2025])
    assert "The rains of 2025 could not be counted. ValueError: half of it" in run.err


def test_a_season_is_counted_again_when_its_pictures_change(desk):
    """One is made again, or comes late."""
    first = desk.deploy()
    desk.bucket[2024]["s1_rtc/N07W012/2024/3"] = "another mark"
    desk.bucket[2026]["s1_rtc/N07W012/2026/12"] = "a mark"
    second = desk.deploy()
    assert second.counted == [2026, 2024]
    assert_whole(second)
    assert second.seasons[2025] == first.seasons[2025]
    assert second.seasons[2024]["file"] != first.seasons[2024]["file"]


def test_when_that_fails_the_count_from_before_stays(desk):
    first = desk.deploy()
    desk.bucket[2024]["s1_rtc/N07W012/2024/3"] = "another mark"
    desk.fails[2024] = OSError("a file is broken")
    second = desk.deploy()
    assert second.files == first.files
    assert "2024 could not be counted, so the count from before stays. OSError" in second.err


def test_a_count_never_gives_way_to_one_of_fewer_pictures(desk):
    """The bucket loses a square of a season. What is left could be counted, and the site has
    the only copy of the better count. One more in another square does not make up for it."""
    first = desk.deploy()
    del desk.bucket[2023]["s1_rtc/N08W014/2023/0"]
    desk.bucket[2023]["s1_rtc/N07W012/2023/12"] = "a mark"
    second = desk.deploy()
    assert second.counted == []
    assert second.files == first.files
    assert "fewer pictures of the rains of 2023" in second.err and "N08W014" in second.err


def test_a_picture_of_the_morning_does_not_make_up_for_one_of_the_evening(desk):
    """Those of the morning are in the bucket since 2026, and are not counted."""
    desk.bucket[2023] |= {f"s1_rtc/N08W014/2023/{n}m": "a mark" for n in (2, 5)}
    first = desk.deploy()
    assert first.seasons[2023]["pictures"] == dict.fromkeys(SQUARES, 12)
    del desk.bucket[2023]["s1_rtc/N08W014/2023/0"]
    desk.bucket[2023] |= {f"s1_rtc/N08W014/2023/{n}m": "a mark" for n in (7, 8, 9)}
    second = desk.deploy()
    assert second.counted == []
    assert second.files == first.files
    assert "fewer pictures of the rains of 2023" in second.err
    # And one of the morning less is no loss.
    desk.bucket[2023]["s1_rtc/N08W014/2023/0"] = "a mark"
    del desk.bucket[2023]["s1_rtc/N08W014/2023/2m"]
    third = desk.deploy()
    assert (third.counted, third.err) == ([2023], "")


def test_other_settings_count_everything_again(desk):
    """With fewer pictures too. The old count is not what the methods page describes."""
    desk.deploy()
    del desk.bucket[2023]["s1_rtc/N08W014/2023/0"]
    desk.way = "a threshold of -17 dB"
    second = desk.deploy()
    assert second.counted == NINE[::-1]
    assert_whole(second)


def test_other_settings_count_the_nine_that_the_map_stays_with(desk):
    """2027 could not be counted, and the map is still of 2018 to 2026. If 2018 were left as it
    was, there would be no nine in a row by the new settings, and no map until 2036."""
    desk.deploy()
    desk.fails[2027] = OSError("too few passes")
    desk.deploy(date(2027, 12, 22))
    desk.way = "a threshold of -17 dB"
    third = desk.deploy(date(2028, 1, 8))
    assert third.counted == [2027, *NINE[::-1]]
    assert_whole(third)
    assert {one["way"] for one in third.seasons.values()} == {desk.way}


def test_the_oldest_season_stays_until_the_new_one_is_there(desk):
    """Nine in a row is what the map needs. In December 2027 it goes on with the old nine
    until 2027 has been counted."""
    desk.deploy()
    desk.fails[2027] = OSError("not today")
    second = desk.deploy(date(2027, 12, 22))
    assert_whole(second, NINE)
    desk.fails.clear()
    third = desk.deploy(date(2028, 1, 8))
    assert third.counted == [2027]
    assert_whole(third, list(range(2019, 2028)))


# --- a site that does not answer -------------------------------------------------------------


@pytest.fixture(params=["the list", "a file"])
def part(request, desk) -> str:
    """The address of something that the site has, after one deployment."""
    first = desk.deploy()
    return INDEX if request.param == "the list" else (
        f"{SITE}/seasons/{first.seasons[2020]['file']}")


@pytest.mark.parametrize("trouble", [status(503), ConnectionRefusedError("refused"), status(403)],
                         ids=["503", "refused", "403"])
def test_when_the_site_does_not_give_its_counts_there_is_no_deployment(desk, part, trouble):
    """Its pages and its files are down for a while, and the bucket is not. To count the nine
    again would work today. Of a season that the bucket has lost pictures of it would not."""
    desk.web.at[part] = trouble
    was = dict(desk.web.at)
    run = desk.deploy()
    assert not run.out
    assert run.counted == []
    assert desk.web.at == was, "the site stays as it is"
    assert desk.waited in ([], list(S.PATIENCE)), "once, and not for each spelling"
    assert "does not give its counts" in run.err and str(trouble).strip() in run.err


def test_an_answer_from_before_the_last_deployment_is_not_believed(desk):
    """GitHub's cache keeps a 404 for an hour, and a list for ten minutes. The first run asks for
    the list before there is one. The next may start as soon as that one is out, and has to know
    what it counted."""
    S.random.seed(1)
    desk.web.kept = {}
    first = desk.deploy()
    second = desk.deploy()
    assert second.counted == [] and second.files == first.files
    third = desk.deploy(date(2027, 12, 22))
    assert third.counted == [2027]
    fourth = desk.deploy(date(2027, 12, 22))
    assert fourth.counted == [] and fourth.files == third.files
    # A file that was gone once has the same name when it is back.
    del desk.web.at[f"{SITE}/seasons/{fourth.seasons[2020]['file']}"]
    assert desk.deploy(date(2027, 12, 22)).counted == [2020]
    assert desk.deploy(date(2027, 12, 22)).counted == []


def test_a_site_that_knows_only_the_usual_spelling_is_asked_in_that_too(desk, monkeypatch):
    """To believe its 404 would be to count all nine again at every deployment."""
    first = desk.deploy()
    ask = desk.web.urlopen

    def urlopen(request, timeout):
        if "%" in request.full_url:
            raise status(404)
        return ask(request, timeout)

    monkeypatch.setattr(S.web.urllib.request, "urlopen", urlopen)
    second = desk.deploy()
    assert second.counted == [] and second.files == first.files


def test_a_site_that_is_down_for_some_minutes_is_waited_for(desk, part, monkeypatch):
    was, waited = dict(desk.web.at), []

    def sleep(seconds):
        waited.append(seconds)
        if sum(waited) > 500:
            desk.web.at[part] = was[part]

    monkeypatch.setattr(S.web.time, "sleep", sleep)
    desk.web.at[part] = status(503)
    run = desk.deploy()
    assert run.out and run.counted == []
    assert_whole(run)
    assert 800 < sum(S.PATIENCE) < 1000


def test_the_page_of_the_run_says_why_it_stopped(desk, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    desk.web.at[INDEX] = status(503)
    run = desk.deploy()
    assert not run.out
    assert run.said.startswith("::error title=The rainy seasons::The site does not give ")


# --- a site that has something wrong with it -------------------------------------------------


@pytest.mark.parametrize("index", [
    b"<!doctype html>", b"[]", b"{}", b'{"seasons": []}', b'{"seasons": {"the first": {}}}'])
def test_with_a_list_that_is_broken_they_are_counted_from_the_start(desk, index):
    desk.web.at[INDEX] = index
    run = desk.deploy()
    assert run.counted == NINE[::-1]
    assert_whole(run)
    assert "list of its counts is broken" in run.err


def test_a_site_without_counts_is_no_trouble(desk, monkeypatch):
    """There was none before the first deployment that had them. It says why it takes so long."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    run = desk.deploy()
    assert run.counted == NINE[::-1] and desk.waited == []
    assert "::notice title=The rainy seasons::The site has no counts" in run.said
    assert "::warning" not in run.said and "::error" not in run.said


def broken(desk, year: int, **change) -> None:
    """Something else in the site's list about a season."""
    index = json.loads(desk.web.at[INDEX])
    index["seasons"][str(year)] |= change
    desk.web.at[INDEX] = json.dumps(index).encode()


@pytest.mark.parametrize("body", [b"half of it", status(404)], ids=["another file", "404"])
def test_a_file_that_is_not_the_one_in_the_list_is_counted_again(desk, body):
    first = desk.deploy()
    desk.web.at[f"{SITE}/seasons/{first.seasons[2020]['file']}"] = body
    second = desk.deploy()
    assert second.counted == [2020]
    assert_whole(second)
    assert "count of 2020 is lost, and has to be made again" in second.err


@pytest.mark.parametrize("change", [
    {"file": None}, {"file": ""}, {"file": ".."}, {"file": "../../away.tif"},
    {"file": f"2020-{'a' * 300}.tif"}, {"counted": 5}, {"counted": "in December"}],
    ids=["no name", "an empty name", "a folder", "another folder", "too long", "a number",
         "no time"])
def test_a_line_of_the_list_that_makes_no_sense_is_counted_again(desk, change):
    desk.deploy()
    if "file" in change:
        # There is one by that name, and it is what the list says.
        body = b"not a count"
        desk.web.at[f"{SITE}/seasons/{change['file']}"] = body
        change = {**change, "sha256": hashlib.sha256(body).hexdigest()}
    broken(desk, 2020, **change)
    second = desk.deploy()
    assert second.counted == [2020]
    assert_whole(second)
    assert not list(desk.root.rglob("away.tif"))


@pytest.mark.parametrize("what", ["file", "recipe", "way", "sha256", "pictures", "counted"])
def test_a_line_of_the_list_that_lacks_something_is_counted_again(desk, what):
    """If not, the run would stop at it later on, and so would every run after that."""
    desk.deploy()
    index = json.loads(desk.web.at[INDEX])
    del index["seasons"]["2020"][what]
    desk.web.at[INDEX] = json.dumps(index).encode()
    second = desk.deploy()
    assert second.counted == [2020]
    assert_whole(second)


# --- a folder that has counts already, as on a laptop -----------------------------------------


def test_what_is_finished_in_the_folder_is_not_counted_twice(desk):
    """Nor when the site does not have it."""
    first = desk.deploy()
    folder = desk.folder(1)
    desk.counted.clear()
    assert S.main(["--public", str(folder.parent)], TODAY) == 0
    desk.web.at.clear()
    assert S.main(["--site", SITE, "--public", str(folder.parent)], TODAY) == 0
    assert desk.counted == []
    assert {f.name: f.read_bytes() for f in folder.iterdir()} == first.files
    # What is not whole is.
    (folder / first.seasons[2019]["file"]).unlink()
    (folder / first.seasons[2020]["file"]).write_bytes(b"half of it")
    assert S.main(["--public", str(folder.parent)], TODAY) == 0
    assert desk.counted == [2020, 2019]
    assert {f.name: f.read_bytes() for f in folder.iterdir() if f.name != S.INDEX} == {
        name: body for name, body in first.files.items() if name != S.INDEX}


@pytest.mark.parametrize(("counted", "taken"), [("2020-12-22T04:23:00+00:00", False),
                                                ("2099-12-22T04:23:00+00:00", True)],
                         ids=["earlier", "later"])
def test_of_two_counts_of_a_season_the_later_one_stays(desk, counted, taken):
    first = desk.deploy()
    body = b"another count"
    name = f"2020-{'a' * 16}.tif"
    desk.web.at[f"{SITE}/seasons/{name}"] = body
    broken(desk, 2020, file=name, counted=counted,
           sha256=hashlib.sha256(body).hexdigest())
    folder = desk.folder(1)
    assert S.main(["--site", SITE, "--keep", "--public", str(folder.parent)], TODAY) == 0
    now = S.index_in(folder)
    assert (now[2020]["file"] == name) is taken
    assert {y: now[y] for y in NINE if y != 2020} == {
        y: first.seasons[y] for y in NINE if y != 2020}


def test_keeping_them_asks_nobody_but_the_site(desk, monkeypatch):
    first = desk.deploy()
    monkeypatch.setattr(S, "pictures", lambda *_: pytest.fail("the bucket was asked"))
    public = desk.root / "elsewhere"
    assert S.main(["--site", SITE, "--keep", "--public", str(public)], TODAY) == 0
    assert {f.name: f.read_bytes() for f in (public / S.FOLDER).iterdir()} == first.files


def test_the_list_says_what_it_is(desk):
    """It is in public, and so are the files. They have the false zeros that the map leaves
    out."""
    index = json.loads(desk.deploy().files[S.INDEX])
    assert "not a map" in index["what"] and "0 does not mean dry" in index["what"]
    assert index["credit"].startswith("Contains modified Copernicus Sentinel data 2018, 2019, ")
    assert "Digital Earth Africa" in index["credit"]


# --- the settings ---------------------------------------------------------------------------------


def test_every_number_that_decides_the_count_is_one_of_its_settings(monkeypatch):
    """One that is left out could be changed, with the methods page, and the counts on the site
    would stay as they were."""
    before = S.settings()
    names = ["RAINS_MONTHS", "RAINS_APART_DAYS", "RAINS_TIDE_DAYS", "RAINS_BEST_ANGLE",
             "RAINS_COUNT_VERSION", "S1_WATER_THRESHOLD_DB", "RADAR_AROUND_M", "BBOX"]
    for name in names:
        with monkeypatch.context() as patch:
            patch.setattr(C, name, (77, 78))
            assert S.settings() != before, name
    # The day is where the layer has the slopes from, and counts nothing.
    for change, counts in (({"at": 1}, True), ({"angle": (1.0,) * 6}, True),
                           ({"tidal": True}, True), ({"day": "2025-10-06"}, False)):
        with monkeypatch.context() as patch:
            west, middle, east = S.TRACKS
            patch.setattr(S, "TRACKS", (west, replace(middle, **change), east))
            assert (S.settings() != before) == counts, change


@pytest.mark.parametrize("argv", [["--keep"], ["--site", ""], ["--site", "salone.test"]])
def test_the_site_needs_an_address(argv, tmp_path):
    """The workflow has it from GitHub. If that were empty, it would look like a site that has
    nothing."""
    with pytest.raises(SystemExit) as e:
        S.main([*argv, "--public", str(tmp_path)])
    assert e.value.code == 2
