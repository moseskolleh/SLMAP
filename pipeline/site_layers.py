#!/usr/bin/env python3
"""Make the data layers, and put them where the site is built from.

    python3 pipeline/site_layers.py --site https://moseskolleh.github.io/SLMAP

publish.py puts layers in a bucket. There is no bucket yet (ROADMAP 2.2), and
the site has room: a layer of the whole country is tens of megabytes out of the
gigabyte that GitHub Pages allows. So .github/workflows/pages.yml runs this
before it builds the site, as it cuts the background map, and the layers go out
with the pages.

For each layer in LAYERS:

  1. Ask its module what it would be made from today. That takes half a minute and
     downloads no data: which months there are and whether any was made again,
     and the settings in config.py. If a source that has a new month every month has had none
     for long, the run says so in a warning.
  2. If the site already has the layer made from exactly that, take the copy
     from the site. Most deployments end here.
  3. If not, make it: the numbers, then the tiles in the colours of the legend,
     then every tile read back and checked.
  4. If that fails, carry over the site's copy. It is older, and says how old.
     It has to be made with the settings of today, though: its methods page
     goes out with it, and gives those and no others.
  5. If there is none, leave the layer "not built yet". The site goes out
     without it, and the run says so in a warning.

With --keep nothing is made and nobody is asked but the site. It is what the
workflow falls back on when a run of this script broke off or took too long. A
layer that the run had finished by then goes out, and for the others the site's
copies are carried over as in 4.

Each way ends in the same checks as publish.py's, by the same code: tiles that
were not made for the legend the manifest describes are refused, and a layer
without a citation or with an unfinished methods page is held back. One layer
that is refused does not keep the others from the site. What passes is written
into data/manifest.json. That edit is for the build that follows and is not
committed: in the repository a layer is what it is before anyone has made it.

Every run that ends well also stamps the manifest's `generated` with the time,
with --keep too, and also when it has no layer for the site. A reader's browser
can hold the manifest of an earlier visit, and the page goes by `generated` to
tell the older of two from the newer. So no build may go out without it: when
even --keep breaks off, the workflow stamps the committed manifest itself.

Why the names are fixed
-----------------------
In a bucket every file is named for its contents, because the old one stays
beside the new. A deployment of the site replaces everything at once, so a page
that was open would ask for a name that is gone. Under a fixed name it gets the
new file, and the map notices from the ETag that it is another one.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import fields  # noqa: E402
import palettes  # noqa: E402
import publish  # noqa: E402
import web  # noqa: E402

#: The layers that can be made without an account anywhere, and the module that
#: makes each. Flood frequency is not one of them. The record that water-seen is
#: made from was checked against Freetown and does not show its floods, and nor does
#: the radar that water-in-rains is made from. That is why each of those two has a name
#: of its own (docs/flood-check.md, docs/radar-check.md).
LAYERS = {
    "water-seen": "flood.water_seen",
    "water-in-rains": "flood.water_in_rains",
    "terrain-susceptibility": "terrain.hand",
    "vegetation-anomaly": "vegetation.anomaly",
}

#: Where they go under public/, and so under the address of the site.
FOLDER = "layers"
INDEX = "index.json"


@dataclass(frozen=True)
class Made:
    """A layer's tiles on this disk, and the line about them in the index."""

    path: Path
    entry: dict


def digest(of: dict) -> str:
    return hashlib.sha256(json.dumps(of, sort_keys=True).encode()).hexdigest()[:16]


def recipe_id(recipe: dict, layer: dict) -> str:
    """Names everything that decides what the tiles look like: what the layer is
    made from, the legend, and the code that paints it."""
    whole = {
        "made_from": recipe,
        "legend": palettes.render_contract(layer["palette"], layer["domain"]),
        "unit": layer["unit"],
        "tiler": C.RASTER_PACKAGER_VERSION,
        "minzoom": C.TILE_MIN_ZOOM,
    }
    return digest(whole)


def settings_id(module) -> str:
    """Names what we decide about a layer, and not what its source has today.
    A copy with another recipe may be last month's, and may stay up. One with
    other settings is not what its methods page describes, and may not. The
    tiler's version is left out: it changes how tiles are cut, not what they
    say. The legend has a check of its own."""
    return digest(module.settings())


def commit() -> str:
    """The commit this runs from, for the archive's metadata."""
    known = os.getenv("GITHUB_SHA")
    if known:
        return known
    git = subprocess.run(["git", "-C", str(C.ROOT), "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=False)
    return git.stdout.strip() or "unknown"


def make(layer: dict, plan, recipe: str, work: Path) -> Made:
    """The layer from its source: the numbers, the tiles, the check of both."""
    import rasterio
    import rastertiles
    import staging

    field = plan.build(work)
    with rasterio.open(field.path) as src:
        pixel, nodata = src.transform.a, src.nodata
    spec = replace(
        rastertiles.spec_for(publish.load(), layer["id"], pixel, band=field.band, scale=1.0,
                             count_band=None),
        nodata=nodata, coverage_min=field.cover,
    )
    source = staging.data_digest(field.path)
    meta = rastertiles.TileMeta(
        period=field.period, params_hash=recipe, source_sha256=source,
        packager=f"site_layers/{C.RASTER_PACKAGER_VERSION}", gate="cleared", ee_operation=None,
        git_sha=commit(), attribution=rastertiles.attribution(field.credit, layer["citation"]),
    )
    path = work / f"{layer['id']}.pmtiles"
    report = rastertiles.render(field.path, path, spec, meta)
    checked = rastertiles.verify_tiles(path, spec, report, field.path)
    print(f"  {checked.tiles:,} tiles, zoom {spec.minzoom} to {spec.maxzoom}, "
          f"{path.stat().st_size / 1e6:.1f} MB; {checked.samples:,} pixels worked out again")
    return Made(path, {
        "recipe": recipe,
        "period": field.period,
        "updated": field.updated,
        "sha256": publish.sha256_of(path),
        "bytes": path.stat().st_size,
    })


def index_of(site: str) -> dict:
    """What the site has now, by layer. Empty when it has none, or cannot be
    asked: a first deployment has nothing to look at."""
    try:
        index = json.loads(web.get(f"{site}/{FOLDER}/{INDEX}"))
        return index if isinstance(index, dict) else {}
    except (OSError, ValueError) as e:
        print(f"no layers on the site to go by: {e}")
        return {}


def index_in(folder: Path) -> dict:
    """The same, of a run on this machine that broke off."""
    try:
        index = json.loads((folder / INDEX).read_text())
        return index if isinstance(index, dict) else {}
    except (OSError, ValueError):
        return {}


def carry_over(layer_id: str, entry: dict, site: str, work: Path) -> Made:
    """The site's copy, as the site's own index describes it."""
    path = work / f"live-{layer_id}.pmtiles"
    web.download(f"{site}/{FOLDER}/{layer_id}.pmtiles", path, sha256=entry["sha256"])
    return Made(path, entry)


def from_site(layer: dict, entry: dict, module, site: str, work: Path) -> Made:
    """The site's copy, if it may go out again: made with the settings of today,
    and for the legend of today."""
    if entry.get("settings") != settings_id(module):
        raise publish.ArtefactError("it was made with other settings than the ones of today")
    made = carry_over(layer["id"], entry, site, work)
    check(layer, made)
    return made


def late(newest: str | None, today: dt.date) -> str | None:
    """What to say of a source that has a new month every month, and has had
    none for long. Nothing else would show it: with the same months there the
    recipe is the same, and every run would find that nothing has changed."""
    if newest is None:
        return None
    days = (today - fields.ended(newest)).days
    if days <= C.NEWEST_MONTH_MAX_AGE_DAYS:
        return None
    return (f"The newest month that its source has is {newest}, which ended {days} days ago. The "
            f"source may have stopped, moved to another version folder, or lost a tile.")


def warn(layer_id: str, message: str) -> None:
    text = " ".join(message.split())
    if os.getenv("GITHUB_ACTIONS"):
        print(f"::warning title=Layer {layer_id}::{text}")
    else:
        print(f"  ! {text}", file=sys.stderr)


def obtain(layer: dict, live: dict, site: str, work: Path, today: dt.date, *,
           rebuild: bool = False) -> Made | None:
    """The layer by the first way that works, or None."""
    layer_id = layer["id"]
    entry = live.get(layer_id)
    module = importlib.import_module(LAYERS[layer_id])
    try:
        plan = module.plan()
        if message := late(plan.newest, today):
            warn(layer_id, message)
        recipe = recipe_id(plan.recipe, layer)
        if entry and entry.get("recipe") == recipe and not rebuild:
            try:
                made = from_site(layer, entry, module, site, work)
                print("  nothing has changed: taken from the site")
                return made
            except (OSError, KeyError, publish.ArtefactError) as e:
                print(f"  the site's copy could not be used, so it is made again: {e}")
                entry = None
        made = make(layer, plan, recipe, work)
        check(layer, made)
        made.entry["settings"] = settings_id(module)
        return made
    except Exception as e:
        # Whatever went wrong, the site can still go out with what it has.
        traceback.print_exc()
        failure = f"{type(e).__name__}: {e}"
    if entry:
        try:
            made = from_site(layer, entry, module, site, work)
            warn(layer_id, f"It could not be made, so the copy from {entry['period']} stays up. "
                           f"{failure}")
            return made
        except Exception as e:
            failure += f". Nor could the site's copy be used: {type(e).__name__}: {e}"
    warn(layer_id, f"It could not be made, and there is no copy that may stand in for it, so it "
                   f"is left out. {failure}")
    return None


def keep(layer: dict, finished: dict, aside: Path, live: dict, site: str,
         work: Path) -> Made | None:
    """What the run that broke off had finished, the site's copy, or nothing."""
    layer_id = layer["id"]
    if entry := finished.get(layer_id):
        try:
            made = Made(aside / f"{layer_id}.pmtiles", entry)
            if entry.get("settings") != settings_id(importlib.import_module(LAYERS[layer_id])):
                raise publish.ArtefactError("it is from a run with other settings")
            if publish.sha256_of(made.path) != entry["sha256"]:
                raise publish.ArtefactError("its file is not the one that was finished")
            check(layer, made)
            print("  finished before the last run broke off")
            return made
        except Exception as e:
            print(f"  what the last run left could not be used: {type(e).__name__}: {e}")
    if layer_id not in live:
        warn(layer_id, "The site has no copy to keep, so it is left out.")
        return None
    try:
        made = from_site(layer, live[layer_id], importlib.import_module(LAYERS[layer_id]),
                         site, work)
        print("  kept as the site has it")
        return made
    except Exception as e:
        warn(layer_id, f"The site's copy could not be kept, so it is left out. "
                       f"{type(e).__name__}: {e}")
        return None


def check(layer: dict, made: Made) -> None:
    """publish.py's check that these tiles are what the manifest describes."""
    manifest = publish.load()
    name = f"{layer['id']}.pmtiles"
    publish.check_artefacts(manifest, [(made.path, name, f"layer:{layer['id']}")])


def main(argv: list[str] | None = None, today: dt.date | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--site", required=True, help="the address the site will have, without a slash")
    p.add_argument("--public", type=Path, default=C.ROOT / "apps" / "web" / "public")
    p.add_argument("--only", choices=sorted(LAYERS), action="append",
                   help="make this layer and leave the others out")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--rebuild", action="store_true",
                     help="make every layer, even if the site has it")
    how.add_argument("--keep", action="store_true",
                     help="make nothing, and take along what the site has")
    a = p.parse_args(argv)
    site = a.site.rstrip("/")
    if not site.startswith(("https://", "http://")):
        p.error(f"--site has to be a full address, not {a.site!r}")
    today = today or dt.datetime.now(dt.UTC).date()

    folder, aside = a.public / FOLDER, C.WORK / "finished"
    shutil.rmtree(aside, ignore_errors=True)
    if a.keep and folder.exists():
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(folder, aside)
    finished = index_in(aside)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    live = index_of(site)
    manifest = publish.load()
    index: dict[str, dict] = {}

    for layer in manifest["layers"]:
        layer_id = layer["id"]
        if layer_id not in LAYERS or (a.only and layer_id not in a.only):
            continue
        print(f"\n{layer_id}")
        reasons = publish.blocking_reasons(manifest, layer)
        if reasons:
            warn(layer_id, f"Held back: {'; '.join(reasons)}")
            continue
        started = time.monotonic()
        work = C.WORK / layer_id
        made = (keep(layer, finished, aside, live, site, work) if a.keep else
                obtain(layer, live, site, work, today, rebuild=a.rebuild))
        if made is None:
            continue
        shutil.copyfile(made.path, folder / f"{layer_id}.pmtiles")
        index[layer_id] = made.entry
        # After each, and not at the end: the time can run out over the next one.
        (folder / INDEX).write_text(json.dumps(index, indent=2) + "\n")
        layer.update(url=f"{site}/{FOLDER}/{layer_id}.pmtiles", status="ready",
                     updated=made.entry["updated"], period=made.entry["period"])
        print(f"  ready: {made.entry['period']}, {time.monotonic() - started:.0f} s")

    manifest["generated"] = publish.now()
    errors = publish.validate(manifest)
    if errors:
        print("\nTHE MANIFEST IS INVALID, so it is not written:", *errors, sep="\n  ",
              file=sys.stderr)
        # Nor is any of it finished, for a run with --keep that comes next.
        (folder / INDEX).unlink(missing_ok=True)
        return 3
    (folder / INDEX).write_text(json.dumps(index, indent=2) + "\n")
    C.MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(f"\n{len(index)} of {len(manifest['layers'])} layers go out with the site")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
