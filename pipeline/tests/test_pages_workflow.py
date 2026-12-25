"""What .github/workflows/pages.yml does when making the data layers goes wrong.

It runs with nobody watching, on every push to main and twice a month. An
install that fails or an hour that runs out may cost the site a new month, but
not a layer that it already has. A test that fails stops the job, and the site
stays as it is.

actionlint, in CI, reads the workflow as a workflow. This reads it for that.
"""
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import config as C
import pytest
import yaml
from flood import rainy_seasons
from jsonschema import Draft202012Validator, FormatChecker

WORKFLOW = C.ROOT / ".github" / "workflows" / "pages.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


@pytest.fixture(scope="module")
def steps(workflow) -> list[dict]:
    return workflow["jobs"]["build"]["steps"]


def the_step_with(steps: list[dict], *words: str) -> int:
    [i] = [i for i, s in enumerate(steps) if all(w in s.get("run", "") for w in words)]
    return i


def the_layers_step(steps: list[dict]) -> int:
    [i] = [i for i, s in enumerate(steps) if s.get("id") == "layers"]
    return i


def test_it_looks_for_a_new_month_twice_a_month(workflow):
    """Once would miss a month that comes after the 8th: by the 8th of the next
    there is a newer one. YAML 1.1 reads the key `on` as true."""
    [schedule] = workflow[True]["schedule"]
    _minute, _hour, days, month, weekday = schedule["cron"].split()
    assert days.split(",") == ["8", "22"]
    assert (month, weekday) == ("*", "*")


def test_the_layers_are_made_only_after_their_own_checks_have_passed(steps):
    check = the_step_with(steps, "pytest", "test_thresholds.py", "test_site_layers.py",
                          "test_rainy_seasons.py")
    assert check < the_counts(steps)[0] < the_layers_step(steps)
    # A failure stops the job. Nothing makes it pass, or passes it over.
    assert not {"continue-on-error", "if"} & set(steps[check])


def the_counts(steps: list[dict]) -> tuple[int, int]:
    """The step that takes the counts of the rainy seasons along, and the one that makes new
    ones."""
    keep, count = (i for i, s in enumerate(steps) if "rainy_seasons.py" in s.get("run", "")
                   and "pytest" not in s["run"])
    return keep, count


def test_an_install_that_fails_does_not_keep_the_layers_from_being_tried(steps):
    """Without its packages site_layers.py still takes along what the site has."""
    install = the_step_with(steps, "--require-hashes")
    assert steps[install]["run"].count("\n") == 0, "the install is to be a step by itself"
    assert steps[install]["continue-on-error"] is True
    assert (install + 1, install + 2) == (the_counts(steps)[1], the_layers_step(steps))
    for step in steps[install + 1:install + 3]:
        assert "pip install" not in step["run"] and "if" not in step


def test_without_the_sites_counts_there_is_no_deployment(steps):
    """Nobody else has them. This step needs nothing that a step before it might have failed
    to install, and when it fails the job stops."""
    keep, count = the_counts(steps)
    assert keep < the_step_with(steps, "--require-hashes") < count
    assert steps[keep]["run"].strip() == (
        'python pipeline/flood/rainy_seasons.py --site "${SITE%/}" --keep')
    assert not {"continue-on-error", "if"} & set(steps[keep])
    # The address, as the layers have it.
    assert steps[keep]["env"] == {"SITE": steps[the_layers_step(steps)]["env"]["SITE"]}
    # It has the time to wait for the list, and then for a file.
    assert steps[keep]["timeout-minutes"] * 60 > 2 * sum(rainy_seasons.PATIENCE)


def test_seasons_that_cannot_be_counted_do_not_keep_the_site_down(steps):
    """An hour is what nine of them take. The step has two, and the layers have their own
    time after that. All of it fits into the six hours that GitHub gives a job."""
    seasons = steps[the_counts(steps)[1]]
    assert seasons["continue-on-error"] is True
    assert 90 <= seasons["timeout-minutes"] <= 150
    assert sum(step.get("timeout-minutes", 0) for step in steps) < 300
    # It goes on from what the step before has put into the folder.
    assert seasons["run"].strip() == "python pipeline/flood/rainy_seasons.py"


def test_the_counts_go_where_the_site_is_built_from_and_not_into_git(steps):
    folder = (rainy_seasons.PUBLIC / rainy_seasons.FOLDER).relative_to(C.ROOT).as_posix()
    assert folder == "apps/web/public/seasons"
    assert f"{folder}/" in (C.ROOT / ".gitignore").read_text().splitlines()
    # Nothing takes them away again.
    assert not any("rm " in s.get("run", "") and "seasons" in s["run"] for s in steps)


def test_when_making_them_breaks_off_the_sites_copies_are_kept(steps):
    i = the_layers_step(steps)
    layers, kept = steps[i], steps[i + 1]
    assert kept["if"] == "steps.layers.outcome != 'success'"
    assert kept["env"] == layers["env"]
    assert layers["run"].strip() + " --keep" in kept["run"]
    # And it gives up in time, without taking the site down with it.
    assert kept["timeout-minutes"] <= 10 < layers["timeout-minutes"]
    assert kept["continue-on-error"] is True


def test_the_last_resort_is_a_stamped_manifest_with_nothing_in_it(steps, tmp_path, schema):
    """Run for real, over what two runs that broke off may have left behind."""
    last = steps[the_step_with(steps, "rm -rf apps/web/public/layers")]
    assert last["if"] == "steps.layers.outcome != 'success' && steps.kept.outcome != 'success'"
    assert "site_layers.py" not in last["run"], "that is what has just failed"

    committed = C.MANIFEST.read_bytes()
    manifest = tmp_path / "data" / "manifest.json"
    manifest.parent.mkdir()
    manifest.write_bytes(committed)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "data/manifest.json"], cwd=tmp_path, check=True)
    manifest.write_text('{"layers": [{"id": "vegetation-anomaly", "status": "rea')
    layers = tmp_path / "apps" / "web" / "public" / "layers"
    layers.mkdir(parents=True)
    (layers / "vegetation-anomaly.pmtiles").write_bytes(b"half of it")
    # The runner has a `python`. A laptop may have only a python3.
    python = tmp_path / "bin" / "python"
    python.parent.mkdir()
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)

    subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", last["run"]],
                   cwd=tmp_path, check=True, capture_output=True,
                   env={**os.environ, "PATH": f"{python.parent}:{os.environ['PATH']}"})

    assert not layers.exists()
    now, was = json.loads(manifest.read_text()), json.loads(committed)
    assert [*Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(now)] == []
    stamped = datetime.fromisoformat(now.pop("generated"))
    assert abs(datetime.now(UTC) - stamped) < timedelta(minutes=5)
    del was["generated"]
    assert now == was
    assert {l["status"] for l in now["layers"]} == {"pending"}
