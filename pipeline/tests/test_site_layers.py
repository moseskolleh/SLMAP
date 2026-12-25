"""What goes out with the site, and what must not.

site_layers.py runs before every deployment, with nobody watching. When
something is wrong it may leave a layer out, or put up an older one that says
how old it is. It may not put up a layer under a legend, a date or a name that
is not its own.

Light tier: the layer here is a stand-in, and so are its tiles. They come from
fakes.fake_pmtiles, with the legend that the manifest of the day describes.
geo/test_site_layers_make.py has the real tiler. `desk.deploy()` is one
deployment: a fresh checkout, a run of site_layers.py, and then the site is
whatever that run made and nothing else, as it is on GitHub Pages.
"""
import hashlib
import http.client
import importlib
import json
import sys
import types
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import config as C
import fakes
import fields
import palettes as P
import publish
import pytest
import site_layers as S
from fakes import status
from jsonschema import Draft202012Validator, FormatChecker

VEGETATION = "vegetation-anomaly"
WATER = "water-seen"
RAINS = "water-in-rains"
TERRAIN = "terrain-susceptibility"
FLOOD = "flood-frequency"
EXPOSURE = "population-exposure"

SITE = "https://salone.test/SLMAP"
INDEX = f"{SITE}/layers/index.json"
TILES = f"{SITE}/layers/{VEGETATION}.pmtiles"

COMMITTED = C.MANIFEST.read_bytes()


def layer_of(m: dict, lid: str = VEGETATION) -> dict:
    return next(l for l in m["layers"] if l["id"] == lid)


class FakeLayer:
    """A layer's module: what it would be made from now, and how it goes."""

    def __init__(self, month: str):
        self.month = month
        #: A number out of config.py that its methods page gives.
        self.threshold = 1000
        #: The newest month of the source, if it is one that has them.
        self.newest: str | None = None
        self.no_plan: Exception | None = None
        self.no_build: Exception | None = None
        #: What to say in the tiles in place of the truth.
        self.tiles_say: dict = {}
        self.planned = self.built = 0

    def settings(self) -> dict:
        return {"threshold": self.threshold}

    def plan(self) -> fields.Plan:
        self.planned += 1
        if self.no_plan:
            raise self.no_plan
        return fields.Plan({**self.settings(), "newest_month": self.month}, self.build,
                           newest=self.newest)

    def build(self, work: Path) -> fields.Field:
        self.built += 1
        if self.no_build:
            raise self.no_build
        return fields.Field(path=work / "field.tif", band="z", period=self.month,
                            updated=f"{self.month}-28T06:00:00Z", credit="a credit")

    def breaks(self, how: str, why: str = "the store is down"):
        self.no_plan = self.no_build = None
        setattr(self, how, OSError(why))


@dataclass
class Deployment:
    code: int
    manifest: dict
    #: The manifest as it was in the checkout, and as this run left it.
    before: bytes
    after: bytes
    public: Path
    out: str
    err: str

    @property
    def layer(self) -> dict:
        return layer_of(self.manifest)

    @property
    def tiles(self) -> bytes | None:
        path = self.public / S.FOLDER / f"{VEGETATION}.pmtiles"
        return path.read_bytes() if path.exists() else None

    @property
    def index(self) -> dict:
        return json.loads((self.public / S.FOLDER / S.INDEX).read_text())


class Desk:
    def __init__(self, root: Path, monkeypatch, capsys):
        self.root, self.patch, self.capsys = root, monkeypatch, capsys
        self.web = fakes.FakeWeb()
        self.layers: dict[str, FakeLayer] = {}
        self.runs = 0
        #: Set, the runs share it, as they do on a laptop. A runner's is new.
        self.work: Path | None = None
        self.public: Path

    def add(self, layer_id: str, month: str = "2026-10") -> FakeLayer:
        layer, module = FakeLayer(month), types.ModuleType(f"fake_{len(self.layers)}")
        module.plan, module.settings = layer.plan, layer.settings
        self.patch.setitem(sys.modules, module.__name__, module)
        self.patch.setitem(S.LAYERS, layer_id, module.__name__)
        self.layers[layer_id] = layer
        return layer

    def make(self, layer: dict, plan, recipe: str, work: Path) -> S.Made:
        """site_layers.make, less the numbers and the tiler."""
        field = plan.build(work)
        says = {
            "layer_id": layer["id"],
            "render": P.render_contract(layer["palette"], layer["domain"]),
            "unit": layer["unit"],
            "period": field.period,
            **self.layers[layer["id"]].tiles_say,
        }
        path = fakes.fake_pmtiles(work / f"{layer['id']}.pmtiles", source_sha256="cd" * 32, **says)
        return S.Made(path, {
            "recipe": recipe,
            "period": field.period,
            "updated": field.updated,
            "sha256": publish.sha256_of(path),
            "bytes": path.stat().st_size,
        })

    def checkout(self, edit=None) -> bytes:
        """The repository as it is committed, with `edit` made to its manifest."""
        self.runs += 1
        here = self.root / f"run-{self.runs}"
        self.public = here / "public"
        self.public.mkdir(parents=True)
        body = COMMITTED
        if edit:
            manifest = json.loads(COMMITTED)
            edit(manifest)
            body = json.dumps(manifest).encode()
        (here / "manifest.json").write_bytes(body)
        self.patch.setattr(C, "MANIFEST", here / "manifest.json")
        self.patch.setattr(C, "WORK", self.work or here / "work")
        return body

    def deploy(self, *argv: str, edit=None, today: date | None = None) -> Deployment:
        before = self.checkout(edit)
        self.web.asked.clear()
        self.capsys.readouterr()
        code = S.main(["--site", SITE, "--public", str(self.public), *argv], today)
        if code == 0:
            folder = self.public / S.FOLDER
            self.web.at = {f"{SITE}/{S.FOLDER}/{f.name}": f.read_bytes() for f in folder.iterdir()}
        after = C.MANIFEST.read_bytes()
        said = self.capsys.readouterr()
        return Deployment(code, json.loads(after), before, after, self.public, said.out, said.err)


@pytest.fixture
def desk(tmp_path, monkeypatch, capsys):
    d = Desk(tmp_path, monkeypatch, capsys)
    methods = tmp_path / "docs" / "methods"
    methods.mkdir(parents=True)
    for layer in json.loads(COMMITTED)["layers"]:
        (methods / f"{layer['methods']}.md").write_text("# A finished page\n")
    monkeypatch.setattr(C, "ROOT", tmp_path)
    monkeypatch.setattr(S, "LAYERS", {})
    monkeypatch.setattr(S, "make", d.make)
    monkeypatch.setattr(S.web.urllib.request, "urlopen", d.web.urlopen)
    monkeypatch.setattr(S.web.time, "sleep", lambda seconds: None)
    # In CI this is set, and then warnings are written another way.
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return d


@pytest.fixture
def vegetation(desk) -> FakeLayer:
    return desk.add(VEGETATION)


def assert_left_out(d: Deployment, layer_id: str = VEGETATION):
    """The site goes out without the layer, and the run says why."""
    assert d.code == 0
    assert layer_of(d.manifest, layer_id)["status"] == "pending"
    assert layer_of(d.manifest, layer_id)["url"] is None
    assert layer_id not in d.index
    assert not (d.public / S.FOLDER / f"{layer_id}.pmtiles").exists()
    assert "  ! " in d.err


def assert_only_stamped(d: Deployment):
    """The manifest as it was committed, but for the time of the run. The page
    needs that to know this manifest from an older one."""
    now, was = dict(d.manifest), json.loads(d.before)
    stamped = datetime.fromisoformat(now.pop("generated"))
    assert abs(datetime.now(UTC) - stamped) < timedelta(minutes=5)
    del was["generated"]
    assert now == was


def assert_valid(m: dict, schema: dict):
    checker = Draft202012Validator(schema, format_checker=FormatChecker())
    assert [e.message for e in checker.iter_errors(m)] == []


# --- the first deployment ----------------------------------------------------------


def test_the_first_deployment_makes_the_layer(desk, vegetation, schema):
    d = desk.deploy()
    assert d.code == 0
    assert vegetation.built == 1
    assert d.layer["url"] == TILES
    assert d.layer["status"] == "ready"
    assert d.layer["updated"] == "2026-10-28T06:00:00Z"
    assert d.layer["period"] == "2026-10"
    assert datetime.fromisoformat(d.manifest["generated"]).tzinfo is not None
    assert_valid(d.manifest, schema)

    entry = d.index[VEGETATION]
    assert entry["sha256"] == hashlib.sha256(d.tiles).hexdigest()
    assert entry["bytes"] == len(d.tiles)
    assert (entry["period"], entry["updated"]) == ("2026-10", d.layer["updated"])


def test_nothing_else_in_the_manifest_changes(desk, vegetation):
    d = desk.deploy()
    was, now = json.loads(d.before), d.manifest
    for m in (was, now):
        del m["generated"]
        for key in ("url", "status", "updated", "period"):
            layer_of(m).pop(key, None)
    assert now == was


@pytest.mark.parametrize("index", [
    status(503),
    b"<!doctype html><title>Not found</title>",
    b"[]",
    # What web.get raises when the connection drops half way, every time.
    http.client.IncompleteRead(b'{"vegetation-', 300),
], ids=["503", "not json", "not an index", "cut short"])
def test_a_site_that_cannot_say_what_it_has_is_taken_to_have_nothing(desk, vegetation, index):
    desk.web.at[INDEX] = index
    d = desk.deploy()
    assert d.code == 0
    assert d.layer["status"] == "ready"
    assert vegetation.built == 1


# --- the second one ----------------------------------------------------------------


def test_what_has_not_changed_is_taken_from_the_site(desk, vegetation):
    first = desk.deploy()
    second = desk.deploy()
    assert vegetation.built == 1
    assert TILES in desk.web.asked
    assert second.tiles == first.tiles
    assert second.layer == first.layer
    assert second.index == first.index
    assert second.err == ""


def new_month(desk, monkeypatch):
    desk.layers[VEGETATION].month = "2026-11"


def new_tiler(desk, monkeypatch):
    monkeypatch.setattr(C, "RASTER_PACKAGER_VERSION", C.RASTER_PACKAGER_VERSION + 1)


def legend(**change):
    return lambda desk, monkeypatch: lambda m: layer_of(m).update(change)


@pytest.mark.parametrize("change", [
    new_month,
    new_tiler,
    legend(domain=[-3, 3]),
    legend(palette="terrain"),
    legend(unit="standard deviations"),
], ids=["recipe", "tiler", "domain", "palette", "unit"])
def test_what_has_changed_is_made_again(desk, vegetation, monkeypatch, change):
    first = desk.deploy()
    second = desk.deploy(edit=change(desk, monkeypatch))
    assert vegetation.built == 2
    assert TILES not in desk.web.asked
    assert second.index[VEGETATION]["recipe"] != first.index[VEGETATION]["recipe"]
    assert second.layer["status"] == "ready"


def test_it_is_made_again_when_asked(desk, vegetation):
    desk.deploy()
    assert desk.deploy("--rebuild").code == 0
    assert vegetation.built == 2


# --- when it cannot be made ----------------------------------------------------------


@pytest.mark.parametrize("how", ["no_plan", "no_build"])
def test_the_sites_copy_stays_up_under_its_own_month(desk, vegetation, how, schema):
    october = desk.deploy()
    vegetation.month = "2026-11"
    vegetation.breaks(how)
    d = desk.deploy()
    assert d.code == 0
    assert d.tiles == october.tiles
    assert d.layer == october.layer
    assert d.layer["period"] == "2026-10"
    assert_valid(d.manifest, schema)
    assert "the copy from 2026-10 stays up" in d.err
    assert "the store is down" in d.err

    # The index still says October's recipe, so the next run tries again.
    assert d.index == october.index
    vegetation.no_plan = vegetation.no_build = None
    assert desk.deploy().layer["period"] == "2026-11"


@pytest.mark.parametrize("how", ["no_plan", "no_build"])
def test_with_no_copy_the_site_goes_out_without_it(desk, vegetation, how):
    vegetation.breaks(how)
    d = desk.deploy()
    assert_left_out(d)
    assert_only_stamped(d)
    assert d.index == {}


def test_a_copy_in_an_old_legend_does_not_stay_up(desk, vegetation):
    """Yesterday's colours beside today's legend would be read wrongly."""
    desk.deploy()
    vegetation.breaks("no_build")
    d = desk.deploy(edit=lambda m: layer_of(m).update(domain=[-3, 3]))
    assert TILES in desk.web.asked
    assert_left_out(d)


@pytest.mark.parametrize("how", ["no_plan", "no_build"])
def test_a_copy_made_with_other_settings_does_not_stay_up(desk, vegetation, how):
    """The methods page goes out in the same build, and gives the new number.
    Nor does it matter that the source has a new month as well."""
    desk.deploy()
    vegetation.threshold = 3000
    vegetation.month = "2026-11"
    vegetation.breaks(how)
    d = desk.deploy()
    assert TILES not in desk.web.asked
    assert_left_out(d)
    assert "other settings" in d.err


def test_a_copy_whose_settings_nobody_wrote_down_does_not_stay_up(desk, vegetation):
    index = desk.deploy().index
    del index[VEGETATION]["settings"]
    desk.web.at[INDEX] = json.dumps(index).encode()
    vegetation.breaks("no_build")
    assert_left_out(desk.deploy())


def test_a_new_tiler_does_not_take_a_good_copy_down(desk, vegetation, monkeypatch):
    first = desk.deploy()
    new_tiler(desk, monkeypatch)
    vegetation.breaks("no_build")
    d = desk.deploy()
    assert d.tiles == first.tiles
    assert d.layer == first.layer


def test_one_layer_that_fails_does_not_keep_back_the_next(desk):
    terrain, vegetation = desk.add(TERRAIN, "2021"), desk.add(VEGETATION)
    terrain.breaks("no_build")
    d = desk.deploy(edit=lambda m: layer_of(m, TERRAIN).update(citation="a citation"))
    assert (terrain.built, vegetation.built) == (1, 1)
    assert_left_out(d, TERRAIN)
    assert d.layer["status"] == "ready"
    assert set(d.index) == {VEGETATION}


def test_what_an_earlier_run_left_behind_does_not_go_out(desk, vegetation, monkeypatch):
    vegetation.breaks("no_build")
    checkout = desk.checkout

    def with_leftovers(edit=None):
        before = checkout(edit)
        (desk.public / S.FOLDER).mkdir()
        (desk.public / S.FOLDER / f"{VEGETATION}.pmtiles").write_bytes(b"from last week")
        return before

    monkeypatch.setattr(desk, "checkout", with_leftovers)
    assert_left_out(desk.deploy())


def test_on_github_a_warning_is_one_line_that_it_will_show(desk, vegetation, monkeypatch):
    """GitHub reads a warning up to the end of the line, and shows no more."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    vegetation.breaks("no_build", why="the store is down\nand so is the other one")
    [line] = [l for l in desk.deploy().out.splitlines() if l.startswith("::warning")]
    assert line.startswith(f"::warning title=Layer {VEGETATION}::")
    assert line.endswith("the store is down and so is the other one")


# --- when there is no time or no way left to make one -----------------------------------


def test_keep_takes_what_the_site_has_and_makes_nothing(desk, vegetation, schema):
    first = desk.deploy()
    vegetation.month = "2026-11"
    planned, built = vegetation.planned, vegetation.built
    d = desk.deploy("--keep")
    assert (vegetation.planned, vegetation.built) == (planned, built)
    assert d.code == 0
    assert (d.tiles, d.layer, d.index) == (first.tiles, first.layer, first.index)
    assert d.manifest["generated"] is not None
    assert d.err == ""
    assert_valid(d.manifest, schema)
    # The index still says October's recipe, so the next run makes November.
    assert desk.deploy().layer["period"] == "2026-11"


def test_keep_without_a_copy_leaves_the_layer_out(desk, vegetation):
    d = desk.deploy("--keep")
    assert vegetation.planned == vegetation.built == 0
    assert_left_out(d)
    assert_only_stamped(d)
    assert "no copy to keep" in d.err


def test_keep_has_the_same_checks(desk, vegetation):
    """Another legend, other settings, another file: each is refused."""
    desk.deploy()
    site = dict(desk.web.at)
    assert_left_out(desk.deploy("--keep", edit=lambda m: layer_of(m).update(domain=[-3, 3])))

    desk.web.at = dict(site)
    vegetation.threshold = 3000
    d = desk.deploy("--keep")
    assert_left_out(d)
    assert "other settings" in d.err

    desk.web.at = {**site, TILES: another_file(desk)}
    vegetation.threshold = 1000
    assert_left_out(desk.deploy("--keep"))

    desk.web.at = dict(site)
    unfinished_page()
    assert_left_out(desk.deploy("--keep"))


@pytest.fixture
def broken_off(desk, monkeypatch):
    """Low ground was finished when the runner stopped the step, over vegetation.
    What runs next is on the same machine, with the manifest as committed: that
    is only written at the end."""
    desk.add(TERRAIN, "2021")
    desk.add(VEGETATION).no_build = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        desk.deploy(edit=lambda m: layer_of(m, TERRAIN).update(citation="a citation"))
    committed = C.MANIFEST.read_bytes()
    assert layer_of(json.loads(committed), TERRAIN)["status"] == "pending"
    monkeypatch.setattr(desk, "checkout", lambda edit=None: committed)
    return desk


def test_a_layer_that_was_finished_goes_out_when_the_next_one_breaks_off(broken_off, schema):
    """On the first deployment the site has no copy of anything. Ten minutes of
    work would be thrown away, and the next run would begin from nothing too."""
    made = (broken_off.public / S.FOLDER / f"{TERRAIN}.pmtiles").read_bytes()
    d = broken_off.deploy("--keep")
    assert (broken_off.public / S.FOLDER / f"{TERRAIN}.pmtiles").read_bytes() == made
    assert layer_of(d.manifest, TERRAIN)["status"] == "ready"
    assert layer_of(d.manifest, TERRAIN)["period"] == "2021"
    assert_left_out(d)
    assert_valid(d.manifest, schema)
    assert broken_off.layers[TERRAIN].built == 1


@pytest.mark.parametrize("how", ["half a file", "other settings"])
def test_what_was_not_finished_or_is_from_before_does_not(broken_off, how):
    if how == "half a file":
        path = broken_off.public / S.FOLDER / f"{TERRAIN}.pmtiles"
        path.write_bytes(path.read_bytes()[:-1])
    else:
        broken_off.layers[TERRAIN].threshold = 3000
    assert_left_out(broken_off.deploy("--keep"), TERRAIN)


def test_keep_and_rebuild_cannot_both_be_meant(desk, vegetation):
    desk.checkout()
    with pytest.raises(SystemExit) as e:
        S.main(["--site", SITE, "--public", str(desk.public), "--keep", "--rebuild"])
    assert e.value.code == 2


# --- a source that has gone quiet -------------------------------------------------------


#: The last day on which it is too early to say so of November.
NOT_YET = date(2026, 12, 1) + timedelta(days=C.NEWEST_MONTH_MAX_AGE_DAYS)


def test_a_source_without_a_new_month_for_long_is_reported(desk, vegetation):
    """Whether the layer is made or taken from the site. With nothing new the
    recipe stays the same, and nothing else would ever say so."""
    vegetation.newest = vegetation.month = "2026-11"
    made = desk.deploy(today=NOT_YET + timedelta(days=1))
    copied = desk.deploy(today=NOT_YET + timedelta(days=1))
    assert vegetation.built == 1
    for d in (made, copied):
        assert d.layer["status"] == "ready"
        assert (f"newest month that its source has is 2026-11, which ended "
                f"{C.NEWEST_MONTH_MAX_AGE_DAYS + 1} days ago") in d.err


def test_a_month_that_is_only_late_is_not_reported(desk, vegetation):
    vegetation.newest = vegetation.month = "2026-11"
    assert desk.deploy(today=NOT_YET).err == ""


def test_a_source_that_is_finished_is_never_late(desk, vegetation):
    assert vegetation.newest is None
    assert desk.deploy(today=date(2040, 1, 1)).err == ""


# --- a copy that is not the one in the index -------------------------------------------


def another_file(desk) -> bytes:
    """Good tiles in the right legend, so that only the digest tells."""
    layer = layer_of(json.loads(COMMITTED))
    return fakes.fake_pmtiles(
        desk.root / "another.pmtiles", layer_id=VEGETATION, unit=layer["unit"], period="2025-03",
        render=P.render_contract(layer["palette"], layer["domain"]), source_sha256="ab" * 32,
    ).read_bytes()


def test_a_copy_that_is_another_file_is_made_again(desk, vegetation):
    first = desk.deploy()
    desk.web.at[TILES] = another_file(desk)
    d = desk.deploy()
    assert vegetation.built == 2
    assert d.tiles == first.tiles


def test_a_copy_that_is_another_file_does_not_stay_up(desk, vegetation):
    desk.deploy()
    desk.web.at[TILES] = another_file(desk)
    vegetation.month = "2026-11"
    vegetation.breaks("no_build")
    d = desk.deploy()
    assert TILES in desk.web.asked
    assert_left_out(d)


def test_an_older_copy_on_this_disk_is_not_taken_for_the_sites(desk, vegetation):
    """On a laptop the work folder is there from the last run. What it holds
    may be September, when the site has October by now."""
    desk.work = desk.root / "work"
    vegetation.month = "2026-09"
    september = desk.deploy()
    assert desk.deploy().tiles == september.tiles  # the site's copy, by way of the work folder

    vegetation.month = "2026-10"
    october = desk.deploy()
    d = desk.deploy()
    assert d.layer["period"] == "2026-10"
    assert d.tiles == october.tiles, "September's tiles went out as October's"


# --- what may not go out ----------------------------------------------------------------


def unfinished_page():
    page = C.ROOT / "docs" / "methods" / f"{VEGETATION}.md"
    page.write_text("# Vegetation\n\n## Validation\n\nTO BE WRITTEN\n")


def no_citation():
    return lambda m: layer_of(m).update(citation=None)


@pytest.mark.parametrize("on_the_site", [False, True])
@pytest.mark.parametrize("why,says", [
    (unfinished_page, "TO BE WRITTEN"),
    (no_citation, "no citation"),
])
def test_a_layer_that_has_not_earned_it_is_held_back(desk, vegetation, on_the_site, why, says):
    """Whether or not the site has it already. It is not even asked for."""
    if on_the_site:
        desk.deploy()
    planned, built = vegetation.planned, vegetation.built
    d = desk.deploy(edit=why())
    assert (vegetation.planned, vegetation.built) == (planned, built)
    assert desk.web.asked == [INDEX]
    assert_left_out(d)
    assert "Held back" in d.err and says in d.err


@pytest.mark.parametrize("say", [
    {"render": P.render_contract("diverging", [-3, 3])},
    {"render": P.render_contract("terrain", [-2, 2])},
    {"unit": "% of observations"},
    {"layer_id": TERRAIN},
], ids=["domain", "palette", "unit", "layer"])
def test_tiles_made_for_another_legend_are_refused(desk, vegetation, say):
    """The tiler takes the legend from the manifest, so this is a fault in the
    code and not in the data. The layer stays off the site, whatever becomes of
    the others."""
    vegetation.tiles_say = say
    d = desk.deploy()
    assert_left_out(d)
    assert_only_stamped(d)
    assert "tiles were rendered" in d.err


def test_a_manifest_that_breaks_the_schema_is_not_written(desk, vegetation):
    vegetation.month = "October"
    d = desk.deploy()
    assert d.code == 3
    assert d.after == d.before
    assert not (d.public / S.FOLDER / S.INDEX).exists()


@pytest.mark.parametrize("site", ["", "/SLMAP", "salone.test/SLMAP"])
def test_a_site_without_a_full_address_is_refused(desk, vegetation, site):
    desk.checkout()
    with pytest.raises(SystemExit) as e:
        S.main(["--site", site, "--public", str(desk.public)])
    assert e.value.code == 2
    assert C.MANIFEST.read_bytes() == COMMITTED
    assert vegetation.planned == 0


# --- which layers it can make -------------------------------------------------------------


def test_flood_and_people_are_not_layers_it_makes(tmp_path):
    """Flood frequency is to be checked against Freetown before anybody sees
    it, and the people in the flood zone are counted from it. ROADMAP 3.7, 5.1."""
    assert FLOOD not in S.LAYERS
    assert EXPOSURE not in S.LAYERS
    for layer_id in (FLOOD, EXPOSURE):
        with pytest.raises(SystemExit) as e:
            S.main(["--site", SITE, "--public", str(tmp_path), "--only", layer_id])
        assert e.value.code == 2


def test_the_layers_it_does_not_make_stay_as_they_were(desk, vegetation):
    d = desk.deploy()
    was = json.loads(d.before)
    for layer_id in (FLOOD, EXPOSURE):
        assert layer_of(d.manifest, layer_id) == layer_of(was, layer_id)
        assert layer_of(d.manifest, layer_id)["status"] == "pending"


def test_people_in_the_flood_zone_could_not_be_made_even_if_it_were_listed(desk):
    """With a module, a citation and a finished page, there is still no way
    from here to a count of people: only a layer with a legend can be made."""
    people = desk.add(EXPOSURE, "2026")
    d = desk.deploy(edit=lambda m: layer_of(m, EXPOSURE).update(citation="a citation"))
    assert people.built == 0
    assert_left_out(d, EXPOSURE)


def test_every_layer_it_makes_is_in_the_manifest_and_has_a_plan(manifest):
    """A name that is in one and not in the other is passed over in silence."""
    assert set(S.LAYERS) <= {l["id"] for l in manifest["layers"]}
    for module in S.LAYERS.values():
        assert callable(importlib.import_module(module).plan)


@pytest.mark.parametrize("layer_id", sorted(S.LAYERS))
def test_the_countrys_outline_is_one_of_every_layers_settings(layer_id, tmp_path, monkeypatch):
    """Every layer is cut to it. Left out, low ground would end at the old
    border for good when a new one comes. It is known without numpy, GDAL or a
    network, because that is when it is asked for."""
    module = importlib.import_module(S.LAYERS[layer_id])
    before = S.settings_id(module)
    outline = json.loads(fields.OUTLINE.read_text())
    outline["features"].pop()
    (tmp_path / "outline.geojson").write_text(json.dumps(outline))
    monkeypatch.setattr(fields, "OUTLINE", tmp_path / "outline.geojson")
    assert S.settings_id(module) != before


def test_every_number_of_the_vegetation_layer_is_one_of_its_settings(monkeypatch):
    """One that is left out could be changed, with its page, and the tiles on the
    site would stay as they were."""
    module = importlib.import_module("vegetation.anomaly")
    before = module.settings()
    names = [n for n in dir(C) if n.startswith("NDVI_")] + ["OVERVIEW_MIN_VALID_FRACTION"]
    assert len(names) > 6
    for name in names:
        with monkeypatch.context() as patch:
            patch.setattr(C, name, 77)
            assert module.settings() != before, name


def test_every_number_of_the_water_layer_is_one_of_its_settings(monkeypatch):
    """Most of all what is left out: with that missing here, the site would keep a
    copy with Freetown on it."""
    module = importlib.import_module("flood.water_seen")
    before = module.settings()
    names = [n for n in dir(C) if n.startswith("WOFS_")]
    names += ["FLOOD_START", "OVERVIEW_MIN_VALID_FRACTION"]
    assert len(names) > 6
    other = {"WOFS_LEFT_OUT": ("SL0301",), "FLOOD_START": "2016-01-01"}
    for name in names:
        with monkeypatch.context() as patch:
            patch.setattr(C, name, other.get(name, 77))
            assert module.settings() != before, name


def test_every_number_of_the_radar_layer_is_one_of_its_settings(monkeypatch):
    """Those that decide what is counted too, and those that say what is a river and what is
    a town, which it has from the other water layer."""
    module = importlib.import_module("flood.water_in_rains")
    before = module.settings()
    # When a season is counted, and not what the count is. See test_rainy_seasons.py.
    when = {"RAINS_LATE_DAYS", "RAINS_MAX_UNSEEN"}
    names = [n for n in dir(C) if n.startswith(("RAINS_", "WOFS_")) and n not in when]
    names += ["RADAR_AROUND_M", "S1_WATER_THRESHOLD_DB", "FLOOD_START"]
    assert len(names) > 18
    other = {"WOFS_LEFT_OUT": ("SL0301",), "FLOOD_START": "2016-01-01", "RAINS_MONTHS": (6, 10),
             "RAINS_AIRFIELDS": (("Lungi", -13.0, 8.6, 2000),)}
    for name in names:
        with monkeypatch.context() as patch:
            patch.setattr(C, name, other.get(name, 77))
            assert module.settings() != before, name


def test_flood_frequency_is_still_held_back(manifest):
    """What was to be made under this name does not show the floods of towns, neither by
    Landsat nor by radar. What the two do show is on the map under two other names, and
    nothing about it makes this one ready. ROADMAP 3.7."""
    reasons = " ".join(publish.blocking_reasons(manifest, layer_of(manifest, FLOOD)))
    assert "TO BE WRITTEN" in reasons
    assert "citation" in reasons
    for layer_id in (WATER, RAINS):
        assert publish.blocking_reasons(manifest, layer_of(manifest, layer_id)) == []


def test_in_the_repository_no_layer_has_been_made(manifest):
    """The manifest that site_layers.py writes is for the build that follows it.
    Committed by mistake, it would promise tiles that nobody has made."""
    for layer in manifest["layers"]:
        assert layer["status"] == "pending", layer["id"]
        assert layer["url"] is None, layer["id"]
        assert layer["updated"] is None, layer["id"]
        assert "period" not in layer, layer["id"]
