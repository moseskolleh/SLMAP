"""pipeline/ops/alert.py: one issue per pipeline, opened when a run fails,
closed only by a real recovery. ROADMAP 10.1, 10.3.

The alert is the last thing between a broken pipeline and nobody knowing.
These guard against the ways it can stay quiet: a run that failed but read
as fine, a WAIT or a dry run that closed an issue nothing had fixed, a canary
hiding behind the monthly run, a GitHub API with a bad minute, an
ALERT_MENTION GitHub will not assign. GitHub is fakes.FakeGitHub.
"""
import re
import subprocess
import sys
import urllib.error
from datetime import UTC, datetime, timedelta

import config as C
import fakes
import pytest
from ops import alert

NOW = datetime(2026, 11, 30, 7, 53, tzinfo=UTC)
GOOD = {"tick": "success", "publish": "success", "finalize": "success", "keepalive": "success"}


def env(**over) -> dict:
    base = {
        "GH_TOKEN": "ghs_test", "GITHUB_REPOSITORY": "owner/slmap",
        "GITHUB_SERVER_URL": "https://github.com", "GITHUB_RUN_ID": "4242",
        "TICK": "success", "PUBLISH": "skipped", "FINALIZE": "skipped", "KEEPALIVE": "success",
        "ACTION": "wait", "CANARY": "", "DRY": "", "MENTION": "@maintainer", "HC": "",
    }
    return {**base, **over}


class Pings:
    def __init__(self, fail=False):
        self.urls, self.fail = [], fail

    def __call__(self, url):
        self.urls.append(url)
        if self.fail:
            raise urllib.error.URLError("down")


def alerting(gh: fakes.FakeGitHub, pipeline="flood", sleeps=None, pings=None, **over) -> int:
    return alert.main([pipeline], env=env(**over), transport=gh,
                      sleep=(sleeps.append if sleeps is not None else lambda s: None),
                      fetch=pings or Pings(), now=lambda: NOW)


# --- what a run means ---------------------------------------------------------------


@pytest.mark.parametrize("results, action, canary, dry, kind", [
    ({**GOOD, "publish": "failure", "finalize": "skipped"}, "process", False, False, "fail"),
    # A timeout reports as cancelled, and is a failure.
    ({**GOOD, "tick": "cancelled", "publish": "skipped"}, "", False, False, "fail"),
    ({**GOOD, "keepalive": "failure"}, "done", False, False, "fail"),
    # A dry run proves nothing, even when every job succeeded.
    (GOOD, "process", False, True, "none"),
    # A publish that succeeded is a recovery; so is finding the layer published.
    (GOOD, "process", False, False, "recover"),
    ({**GOOD, "publish": "skipped", "finalize": "skipped"}, "done", False, False, "recover"),
    # WAIT and START say nothing about whatever failed before.
    ({**GOOD, "publish": "skipped", "finalize": "skipped"}, "wait", False, False, "none"),
    ({**GOOD, "publish": "skipped", "finalize": "skipped"}, "start", False, False, "none"),
    # Before the pipeline exists every job is skipped: nothing to say.
    (dict.fromkeys(GOOD, "skipped"), "", False, False, "none"),
    # A canary recovers when it built, checked and cleaned up.
    ({**GOOD, "publish": "skipped", "keepalive": "skipped"}, "process", True, False, "recover"),
    ({**GOOD, "publish": "skipped", "finalize": "skipped"}, "wait", True, False, "none"),
    ({**GOOD, "tick": "failure", "publish": "skipped"}, "fail", True, False, "fail"),
])
def test_a_run_is_classified_by_what_it_proved(results, action, canary, dry, kind):
    assert alert.classify_flood(results, action, canary, dry).kind == kind


def test_a_canary_has_its_own_issue():
    """A failing canary must not hide behind a healthy monthly run, nor a
    passing one close the monthly run's issue."""
    assert alert.classify_flood(GOOD, "process", True, False).title == alert.CANARY_TITLE
    assert alert.classify_flood(GOOD, "process", False, False).title == alert.FLOOD_TITLE


def test_done_recovers_only_when_the_tick_succeeded():
    """DONE in the outputs of a tick that then failed proves nothing."""
    results = {**GOOD, "tick": "success", "publish": "skipped", "finalize": "skipped"}
    assert alert.classify_flood(results, "done", False, False).kind == "recover"
    assert alert.classify_flood({**results, "tick": "skipped"}, "done", False, False).kind \
        == "none"


@pytest.mark.parametrize("raw, n", [("", 0), ("[]", 0), ('["a", "b"]', 2),
                                    ("not json", 1), ('{"a": 1}', 1), ("[1]", 1)])
def test_unreadable_findings_are_a_finding(raw, n):
    """A watch job that wrote garbage must not read as a clean bill of health."""
    assert len(alert.parse_findings(raw)) == n


def test_the_watchdog_fails_on_findings_or_a_failed_job_and_recovers_when_clean():
    ok = {"watch": "success", "commit-fallback": "success"}
    assert alert.classify_watchdog(ok, []).kind == "recover"
    assert alert.classify_watchdog(ok, ["stale"]).kind == "fail"
    assert alert.classify_watchdog({**ok, "commit-fallback": "failure"}, []).kind == "fail"
    assert alert.classify_watchdog({**ok, "commit-fallback": "skipped"}, []).kind == "recover"
    assert alert.classify_watchdog(dict.fromkeys(ok, "skipped"), []).kind == "none"


def test_each_issue_links_to_the_runbook_section_named_after_it():
    """docs/runbook.md (ROADMAP 10.7) has a section headed with each issue's
    title; the link must land on it, as GitHub slugs a heading."""
    for title, anchor in alert.ANCHORS.items():
        assert anchor == re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")


def test_the_runbook_has_the_section_each_issue_links_to():
    """ROADMAP 10.7. An issue whose link names a section docs/runbook.md does
    not have drops its reader at the top of the page, just when they need the
    paragraph about their failure. Renaming a runbook heading must fail here,
    not in front of the person on call."""
    text = (C.ROOT / alert.RUNBOOK).read_text()
    slugs = {
        re.sub(r"[^a-z0-9 -]", "", line.lstrip("#").strip().lower()).replace(" ", "-")
        for line in text.splitlines()
        if line.startswith("#")
    }
    missing = sorted(set(alert.ANCHORS.values()) - slugs)
    assert not missing, f"{alert.RUNBOOK} has no heading for {missing}"


# --- the issue ----------------------------------------------------------------------


def test_a_failure_opens_one_issue_assigned_and_mentioned():
    gh = fakes.FakeGitHub()
    assert alerting(gh, TICK="failure", ACTION="") == 0
    assert gh.labels == {alert.LABEL}
    (issue,) = gh.issues.values()
    assert issue["title"] == alert.FLOOD_TITLE
    assert [a["login"] for a in issue["assignees"]] == ["maintainer"]
    assert issue["body"].startswith("@maintainer")
    assert "https://github.com/owner/slmap/actions/runs/4242" in issue["body"]
    assert "| tick | failure |" in issue["body"]
    assert f"{alert.RUNBOOK}#{alert.ANCHORS[alert.FLOOD_TITLE]}" in issue["body"]


def test_a_failure_while_the_issue_is_open_comments_on_it():
    """One issue per pipeline, however many days it fails: a new issue a day
    would be noise, and noise gets muted."""
    gh = fakes.FakeGitHub()
    gh.labels.add(alert.LABEL)
    n = gh.add_issue(alert.FLOOD_TITLE, created=NOW - timedelta(days=2))
    assert alerting(gh, TICK="failure") == 0
    assert len(gh.issues) == 1
    assert len(gh.comments[n]) == 1 and gh.comments[n][0].startswith("Failed again")
    assert gh.issues[n]["state"] == "open"


def test_an_existing_label_is_not_an_error():
    gh = fakes.FakeGitHub()
    gh.labels.add(alert.LABEL)
    assert alerting(gh, TICK="failure") == 0
    assert ("POST", "/repos/owner/slmap/labels") in [(m, p) for m, p, _q, _b in gh.calls]


def test_a_recovery_closes_the_issue_as_completed():
    gh = fakes.FakeGitHub()
    n = gh.add_issue(alert.FLOOD_TITLE, created=NOW - timedelta(days=3))
    assert alerting(gh, PUBLISH="success", FINALIZE="success", ACTION="process") == 0
    assert gh.issues[n]["state"] == "closed"
    assert gh.issues[n]["state_reason"] == "completed"
    assert gh.comments[n][-1].startswith("Recovered: published")


@pytest.mark.parametrize("over", [
    {"ACTION": "wait"},
    {"ACTION": "start"},
    {"ACTION": "process", "PUBLISH": "success", "DRY": "true"},
])
def test_only_a_real_recovery_closes_the_issue(over):
    """An export that started, or a dry run that built, says nothing about
    the collect or the publish that failed."""
    gh = fakes.FakeGitHub()
    n = gh.add_issue(alert.FLOOD_TITLE, created=NOW - timedelta(days=1))
    assert alerting(gh, **over) == 0
    assert gh.issues[n]["state"] == "open" and gh.comments[n] == []


def test_a_canary_failure_leaves_the_monthly_issue_alone():
    gh = fakes.FakeGitHub()
    monthly = gh.add_issue(alert.FLOOD_TITLE, created=NOW - timedelta(days=1))
    assert alerting(gh, TICK="failure", CANARY="true", KEEPALIVE="skipped") == 0
    assert gh.comments[monthly] == []
    assert [i["title"] for i in gh.issues.values()] == [alert.FLOOD_TITLE, alert.CANARY_TITLE]
    # and its success closes only its own
    assert alerting(gh, FINALIZE="success", CANARY="true", ACTION="process",
                    KEEPALIVE="skipped") == 0
    assert gh.issues[monthly]["state"] == "open"
    assert gh.issues[2]["state"] == "closed"


def test_an_unassignable_mention_still_gets_the_issue_opened():
    """ALERT_MENTION set to someone GitHub will not assign here (a typo, not
    a collaborator) must not cost the alert."""
    gh = fakes.FakeGitHub(assignable=())
    assert alerting(gh, TICK="failure", MENTION="@someone-else") == 0
    (issue,) = gh.issues.values()
    assert issue["assignees"] == [] and issue["body"].startswith("@someone-else")


@pytest.mark.parametrize("raw, mention, assignee", [
    ("@maintainer", "@maintainer", "maintainer"),
    ("maintainer", "@maintainer", "maintainer"),
    ("@sl-org/data-team", "@sl-org/data-team", None),
    ("", "", None),
    ("not a login; rm -rf", "", None),
])
def test_alert_mention_is_a_login_or_a_team(raw, mention, assignee):
    assert alert.Who.parse(raw) == alert.Who(mention, assignee)


# --- when GitHub has a bad minute ----------------------------------------------------


def test_a_5xx_or_a_dropped_connection_is_retried():
    gh = fakes.FakeGitHub()
    gh.fail = [502, urllib.error.URLError("reset"), 503]
    sleeps = []
    assert alerting(gh, sleeps=sleeps, TICK="failure") == 0
    assert sleeps == list(alert.RETRY_WAITS)
    assert len(gh.issues) == 1


def test_an_alert_that_cannot_be_sent_fails_the_run():
    """If GitHub cannot be told, the run goes red, and GitHub's own failure
    email is the alert."""
    gh = fakes.FakeGitHub()
    gh.fail = [500] * (len(alert.RETRY_WAITS) + 1)
    sleeps = []
    assert alerting(gh, sleeps=sleeps, TICK="failure") == 1
    assert gh.issues == {} and len(sleeps) == len(alert.RETRY_WAITS)


@pytest.mark.parametrize("over", [{"GH_TOKEN": "wrong"}, {"GH_TOKEN": ""},
                                  {"GITHUB_REPOSITORY": "not a repo"}])
def test_a_wrong_token_or_repository_fails_the_run_without_retrying(over):
    gh = fakes.FakeGitHub()
    sleeps = []
    assert alerting(gh, sleeps=sleeps, TICK="failure", **over) == 1
    assert sleeps == [] and len(gh.calls) <= 1


# --- the dead-man's switch -------------------------------------------------------------


def test_healthchecks_hears_every_run_but_a_failing_one(capsys):
    gh, pings = fakes.FakeGitHub(), Pings()
    url = "https://hc-ping.com/secret-uuid"
    alerting(gh, pings=pings, HC=url, ACTION="wait")
    alerting(gh, pings=pings, HC=url, PUBLISH="success", ACTION="process")
    alerting(gh, pings=pings, HC=url, TICK="failure")
    assert pings.urls == [url, url]
    assert "secret-uuid" not in capsys.readouterr().out


def test_a_failed_ping_is_a_warning_not_a_failure(capsys):
    gh = fakes.FakeGitHub()
    assert alerting(gh, pings=Pings(fail=True), HC="https://hc-ping.com/secret-uuid") == 0
    out = capsys.readouterr().out
    assert "::warning::" in out and "secret-uuid" not in out


def test_a_ping_url_that_is_not_https_is_not_fetched():
    pings = Pings()
    assert alerting(fakes.FakeGitHub(), pings=pings, HC="file:///etc/passwd") == 0
    assert pings.urls == []


# --- the watchdog's issue ----------------------------------------------------------------

WATCH_OK = {"WATCH": "success", "COMMIT": "success"}


def watchdog_alert(gh, **over):
    return alerting(gh, "watchdog", **{**WATCH_OK, **over})


def test_watchdog_findings_open_an_issue_that_lists_them():
    gh = fakes.FakeGitHub()
    assert watchdog_alert(gh, WATCH="failure", FINDINGS='["flood-frequency is 46 days old"]') \
        == 0
    (issue,) = gh.issues.values()
    assert issue["title"] == alert.WATCHDOG_TITLE
    assert "- flood-frequency is 46 days old" in issue["body"]


def test_a_clean_watchdog_closes_its_issue():
    gh = fakes.FakeGitHub()
    n = gh.add_issue(alert.WATCHDOG_TITLE, created=NOW - timedelta(days=3))
    assert watchdog_alert(gh, FINDINGS="[]") == 0
    assert gh.issues[n]["state"] == "closed"


def test_the_watchdog_reminds_about_issues_open_a_week():
    """An issue nobody acted on does not just sit there."""
    gh = fakes.FakeGitHub()
    old = gh.add_issue(alert.FLOOD_TITLE, created=NOW - timedelta(days=9))
    new = gh.add_issue(alert.CANARY_TITLE, created=NOW - timedelta(days=2))
    other = gh.add_issue("Some other bug", created=NOW - timedelta(days=90), label="bug")
    assert watchdog_alert(gh, FINDINGS="[]") == 0
    assert gh.comments[old] == [
        "@maintainer: still open after 9 days. Watchdog run: "
        "https://github.com/owner/slmap/actions/runs/4242"]
    assert gh.comments[new] == [] and gh.comments[other] == []


def test_the_watchdogs_own_issue_gets_one_comment_a_run():
    gh = fakes.FakeGitHub()
    gh.labels.add(alert.LABEL)
    n = gh.add_issue(alert.WATCHDOG_TITLE, created=NOW - timedelta(days=30))
    assert watchdog_alert(gh, WATCH="failure", FINDINGS='["x"]') == 0
    assert len(gh.comments[n]) == 1


# --- it must run on nothing but Python -------------------------------------------------


@pytest.mark.parametrize("script", ["alert.py", "watchdog.py"])
def test_the_ops_scripts_need_nothing_but_the_standard_library(script):
    """The alert and watchdog jobs install nothing, so the alert still goes
    out when PyPI, the lock or the geo stack is what broke. -S starts Python
    without site-packages: any third-party import fails here."""
    r = subprocess.run([sys.executable, "-S", str(C.ROOT / "pipeline" / "ops" / script),
                        "--help"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
