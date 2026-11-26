"""pipeline/ops/watchdog.py: the keepalive layers and the weekly health
check. ROADMAP 10.1.

GitHub disables a scheduled workflow after 60 days without repository
activity, and the project is meant to outlive the people who built it. These
guard the defences: a disabled schedule re-enabled and reported, one a person
disabled left alone and reported, a pipeline that stopped succeeding or a
live layer older than STALE_AFTER_DAYS made loud, a check that could not look
treated as a finding rather than a pass, and an empty commit made only after
a quiet spell, in exactly the calls that move a branch safely. GitHub is
fakes.FakeGitHub; the CDN is a function.
"""
import json
from datetime import UTC, datetime, timedelta

import config as C
import fakes
import publish
import pytest
from ops import alert, watchdog

NOW = datetime(2026, 11, 30, 7, 53, tzinfo=UTC)
CDN = "https://data.salone.example"


def github(**kw) -> tuple[fakes.FakeGitHub, alert.GitHub]:
    fake = fakes.FakeGitHub(now=NOW, **kw)
    return fake, alert.GitHub("ghs_test", fake.repo, transport=fake, sleep=lambda s: None)


def live(updated) -> callable:
    """A CDN serving a manifest whose flood layer was last updated then."""
    def fetch(url):
        assert url == f"{CDN}/manifest.json"
        stamp = updated if updated is None or isinstance(updated, str) else updated.isoformat()
        return json.dumps({"layers": [{"id": "flood-frequency", "updated": stamp}]}).encode()
    return fetch


def healthy(fake: fakes.FakeGitHub) -> None:
    fake.add_run("flood.yml", started=NOW - timedelta(hours=27))


def checked(fake, gh, *, updated=NOW - timedelta(days=20), cdn=CDN, paused=False, fetch=None):
    return watchdog.check(gh, cdn_base=cdn, paused=paused, now=NOW,
                          fetch=fetch or live(updated))


# --- the schedules ----------------------------------------------------------------------


def test_a_healthy_pipeline_has_no_findings_and_both_schedules_are_enabled_again():
    """PUT enable on an active workflow may be what resets the 60-day timer,
    so it is sent every week whether or not it is needed."""
    fake, gh = github()
    healthy(fake)
    report = checked(fake, gh)
    assert report.findings == []
    enables = [p for p in fake.paths("PUT") if p.endswith("/enable")]
    assert enables == [f"PUT /repos/{fake.repo}/actions/workflows/{wf}/enable"
                       for wf in watchdog.WATCHED]


def test_a_schedule_github_disabled_is_enabled_again_and_reported():
    fake, gh = github()
    healthy(fake)
    fake.workflows["flood.yml"] = "disabled_inactivity"
    report = checked(fake, gh)
    assert fake.workflows["flood.yml"] == "active"
    assert len(report.findings) == 1 and "disabled by GitHub" in report.findings[0]


def test_a_schedule_a_person_disabled_is_left_disabled_and_reported():
    """Disabling a workflow by hand was a decision; the documented pause is
    FLOOD_PAUSED. The watchdog says so rather than overriding it."""
    fake, gh = github()
    healthy(fake)
    fake.workflows["flood.yml"] = "disabled_manually"
    report = checked(fake, gh)
    assert fake.workflows["flood.yml"] == "disabled_manually"
    assert f"PUT /repos/{fake.repo}/actions/workflows/flood.yml/enable" not in fake.paths()
    assert any("disabled by hand" in f and "FLOOD_PAUSED" in f for f in report.findings)


def test_a_schedule_that_cannot_be_checked_is_a_finding():
    fake, gh = github()
    healthy(fake)
    fake.fail = [403]
    report = checked(fake, gh)
    assert len(report.findings) == 1 and "could not check or enable flood.yml" \
        in report.findings[0]


@pytest.mark.parametrize("hours, stale", [(27, False), (71, False), (73 + 24, True)])
def test_a_flood_pipeline_without_a_recent_successful_run_is_a_finding(hours, stale):
    """flood.yml runs daily and a paused or waiting run still succeeds, so
    three days without one means it is failing or not running at all."""
    fake, gh = github()
    fake.add_run("flood.yml", started=NOW - timedelta(hours=hours))
    fake.add_run("flood.yml", started=NOW - timedelta(hours=2), conclusion="failure")
    fake.add_run("flood.yml", started=NOW - timedelta(hours=1), event="workflow_dispatch")
    report = checked(fake, gh)
    assert bool(report.findings) is stale
    if stale:
        assert "last successful scheduled run" in report.findings[0]


def test_a_flood_pipeline_that_never_succeeded_is_a_finding():
    fake, gh = github()
    report = checked(fake, gh)
    assert report.findings == ["flood.yml has no successful scheduled run."]


# --- the published layer -----------------------------------------------------------------


@pytest.mark.parametrize("days, stale", [(44, False), (C.STALE_AFTER_DAYS, False), (46, True)])
def test_a_live_layer_older_than_stale_after_days_is_a_finding(days, stale):
    """ROADMAP 10.1: alert when the map readers see has not been refreshed in
    45 days, whatever the reason."""
    fake, gh = github()
    healthy(fake)
    report = checked(fake, gh, updated=NOW - timedelta(days=days, hours=1))
    assert bool(report.findings) is stale
    if stale:
        assert f"{days} days ago" in report.findings[0]


@pytest.mark.parametrize("cdn", ["", publish.PLACEHOLDER_CDN, publish.PLACEHOLDER_CDN + "/"])
def test_freshness_is_skipped_and_said_while_there_is_no_cdn(cdn):
    fake, gh = github()
    healthy(fake)

    def fetch(url):
        raise AssertionError("nothing to fetch")

    report = checked(fake, gh, cdn=cdn, fetch=fetch)
    assert report.findings == []
    assert any(n.startswith("freshness not checked: CDN_BASE") for n in report.notes)


def test_freshness_is_skipped_and_said_before_the_first_publish():
    fake, gh = github()
    healthy(fake)
    report = checked(fake, gh, updated=None)
    assert report.findings == []
    assert any("never been published" in n for n in report.notes)


def _refused(url):
    raise OSError("connection refused")


@pytest.mark.parametrize("fetch, says", [
    (_refused, "could not read the live manifest"),
    (lambda url: b"<html>not json</html>", "could not read the live manifest"),
    (lambda url: b'{"layers": []}', "has no flood-frequency layer"),
    (lambda url: b'{"layers": [{"id": "flood-frequency", "updated": "last week"}]}',
     "not a date"),
])
def test_a_live_manifest_that_cannot_be_read_is_a_finding(fetch, says):
    """A check that could not look is never a pass."""
    fake, gh = github()
    healthy(fake)
    report = checked(fake, gh, fetch=fetch)
    assert len(report.findings) == 1 and says in report.findings[0]


def test_a_cdn_that_is_not_https_is_a_finding():
    fake, gh = github()
    healthy(fake)
    assert checked(fake, gh, cdn="http://data.salone.example").findings


def test_a_pause_is_said_and_does_not_silence_freshness():
    fake, gh = github()
    healthy(fake)
    report = checked(fake, gh, paused=True, updated=NOW - timedelta(days=60))
    assert any("FLOOD_PAUSED" in n for n in report.notes)
    assert any("60 days ago" in f for f in report.findings)


def test_the_placeholder_is_publish_pys():
    """watchdog.py cannot import publish.py on the sparse checkout it runs
    on, so it restates the placeholder; the two must not drift."""
    assert watchdog.PLACEHOLDER_CDN == publish.PLACEHOLDER_CDN


# --- the commands ----------------------------------------------------------------------------


def run(fake, argv, **kw):
    env = {"GH_TOKEN": "ghs_test", "GITHUB_REPOSITORY": fake.repo, "CDN_BASE": CDN, **kw}
    return watchdog.main(argv, env=env, transport=fake, sleep=lambda s: None,
                         fetch=live(NOW - timedelta(days=3)), now=lambda: NOW)


def test_check_writes_its_findings_for_the_alert_job_and_fails_the_run(tmp_path):
    fake = fakes.FakeGitHub(now=NOW)
    out, summary = tmp_path / "out", tmp_path / "summary"
    assert run(fake, ["check", "--github-output", str(out), "--summary", str(summary)]) == 1
    (line,) = out.read_text().splitlines()
    assert line.startswith("findings=")
    assert alert.parse_findings(line.removeprefix("findings=")) == [
        "flood.yml has no successful scheduled run."]
    assert "**FINDING**" in summary.read_text()


def test_a_clean_check_passes_with_an_empty_list(tmp_path):
    fake = fakes.FakeGitHub(now=NOW)
    healthy(fake)
    out = tmp_path / "out"
    assert run(fake, ["check", "--github-output", str(out)]) == 0
    assert out.read_text() == "findings=[]\n"


def test_keepalive_enables_both_and_fails_when_it_cannot():
    """A keepalive that quietly stopped working is the failure ROADMAP 10.1
    is about: flood.yml's alert must hear of it."""
    fake = fakes.FakeGitHub(now=NOW)
    assert run(fake, ["keepalive"]) == 0
    assert len([p for p in fake.paths("PUT") if p.endswith("/enable")]) == 2
    refused = fakes.FakeGitHub(now=NOW)
    refused.fail = [None, 403]  # the state is read, then the enable is refused
    assert run(refused, ["keepalive"]) == 1
    by_hand = fakes.FakeGitHub(now=NOW)
    by_hand.workflows["watchdog.yml"] = "disabled_manually"
    assert run(by_hand, ["keepalive"]) == 1
    assert run(fakes.FakeGitHub(now=NOW), ["keepalive"], GH_TOKEN="revoked") == 1


# --- the commit fallback --------------------------------------------------------------------


def test_no_commit_while_the_branch_is_active():
    fake = fakes.FakeGitHub(now=NOW)
    head = fake.add_commit(date=NOW - timedelta(days=49, hours=23))
    assert run(fake, ["heartbeat-commit", "--quiet-days", "50"]) == 0
    assert fake.paths("POST") == [] and fake.paths("PATCH") == []
    assert fake.refs["main"] == head


def test_an_empty_commit_after_fifty_quiet_days():
    """The commit reuses its parent's tree, so it changes no file, and moves
    the branch only as a fast-forward: nobody's push is overwritten."""
    fake = fakes.FakeGitHub(now=NOW)
    head = fake.add_commit(date=NOW - timedelta(days=50, hours=1))
    assert run(fake, ["heartbeat-commit", "--quiet-days", "50"]) == 0
    r = f"/repos/{fake.repo}"
    assert fake.paths() == [
        f"GET {r}", f"GET {r}/git/ref/heads/main", f"GET {r}/git/commits/{head}",
        f"POST {r}/git/commits", f"PATCH {r}/git/refs/heads/main",
    ]
    new = fake.refs["main"]
    assert fake.commits[new]["parents"] == [head]
    assert fake.commits[new]["tree"] == fake.commits[head]["tree"]
    assert fake.commits[new]["message"] == "keepalive: no commit for 50 days (ROADMAP 10.1)"
    assert fake.calls[-1][3]["force"] is False


def test_a_protected_branch_fails_the_job():
    """Branch protection that refuses the bot fails loudly; the maintainer
    then allows it or sets KEEPALIVE_COMMIT=false."""
    fake = fakes.FakeGitHub(now=NOW)
    head = fake.add_commit(date=NOW - timedelta(days=80))
    fake.protected = True
    assert run(fake, ["heartbeat-commit"]) == 1
    assert fake.refs["main"] == head


def test_the_default_branch_is_the_one_kept_alive():
    fake = fakes.FakeGitHub(now=NOW, default_branch="trunk")
    fake.add_commit(date=NOW - timedelta(days=51))
    assert run(fake, ["heartbeat-commit"]) == 0
    assert fake.paths("PATCH") == [f"PATCH /repos/{fake.repo}/git/refs/heads/trunk"]
