#!/usr/bin/env python3
"""Keep the scheduled pipelines alive, and say when they are not. ROADMAP 10.1.

    python3 pipeline/ops/watchdog.py check            # watchdog.yml's `watch` job
    python3 pipeline/ops/watchdog.py keepalive        # flood.yml's `keepalive` job
    python3 pipeline/ops/watchdog.py heartbeat-commit --quiet-days 50
                                                      # watchdog.yml's `commit-fallback`

GitHub disables a scheduled workflow after 60 days without activity in the
repository, and says so only in an email. For a project meant to outlive its
funding that is the failure mode (docs/hosting.md). Nothing GitHub documents
says which call resets the timer, so the defence is layered:

  1. flood.yml re-enables both workflows daily, watchdog.yml weekly
     (`keepalive`). Each keeps the other alive, so a flood.yml that has been
     disabled cannot silence its own alarm.
  2. `check`, weekly from watchdog.yml: each workflow's state, the last
     successful scheduled flood run, and how old the live flood layer is.
     The last of these is ROADMAP 10.1's 45-day alert, and it fires whatever
     the cause: a disabled schedule, a pause someone forgot, a month that
     never published.
  3. `heartbeat-commit`: an empty commit on the default branch once it has
     been quiet for 50 days, made through the API so nothing is pushed from a
     runner. Off with the repository variable KEEPALIVE_COMMIT=false.
  4. Outside the repository, an optional healthchecks.io check that alert.py
     pings, for the one failure nothing here can report: GitHub running
     nothing at all.

A workflow a person disabled by hand is never re-enabled: that was a decision,
and overriding it would make the documented pause (FLOOD_PAUSED=true) the
only way to stop the pipeline that works. It is reported instead.

`check` writes its findings as a JSON list to the job's outputs for alert.py
and exits 1 when there are any, so the run is red and GitHub's own email goes
out as well as the issue.

Stdlib only, and nothing from the pipeline but config.py: the job runs on a
sparse checkout of pipeline/ops with no pip install.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

from ops import alert  # noqa: E402

#: Every workflow with a schedule. test_workflows.py holds this to the files
#: in .github/workflows: a scheduled workflow missing here is one nothing
#: keeps alive.
WATCHED = ("flood.yml", "watchdog.yml")

#: The workflow whose scheduled runs must keep succeeding, and how long it may
#: go without one. It runs daily, and a paused or waiting run still succeeds,
#: so three days without one means it is failing or not running at all.
FLOOD_WORKFLOW = "flood.yml"
LAST_SUCCESS_MAX_DAYS = 3

#: The layer whose age is ROADMAP 10.1's alert.
LAYER_ID = "flood-frequency"

#: publish.PLACEHOLDER_CDN, restated: publish.py cannot be imported on the
#: sparse checkout this runs on. test_watchdog.py holds the two together.
PLACEHOLDER_CDN = "https://data.example.org"

QUIET_DAYS = 50
COMMIT_MESSAGE = "keepalive: no commit for {days} days (ROADMAP 10.1)"

#: What GitHub reports for a workflow, and what each means here.
ACTIVE = "active"
DISABLED_BY_GITHUB = "disabled_inactivity"
DISABLED_BY_HAND = "disabled_manually"


@dataclass
class Report:
    findings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def find(self, text: str) -> None:
        self.findings.append(text)
        print(f"  FINDING  {text}")

    def note(self, text: str) -> None:
        self.notes.append(text)
        print(f"  ok       {text}")


def _when(value: str) -> datetime:
    t = datetime.fromisoformat(value)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


# --- 1. the schedules -----------------------------------------------------------


def keep_enabled(gh: alert.GitHub, report: Report) -> None:
    """Re-enable each watched workflow that GitHub disabled, and enable the
    active ones again too: the call may be what resets the 60-day timer, and
    it costs nothing."""
    for wf in WATCHED:
        path = f"/repos/{gh.repo}/actions/workflows/{wf}"
        try:
            state = (gh.get(path) or {}).get("state")
            if state == DISABLED_BY_HAND:
                report.find(
                    f"{wf} was disabled by hand, so its schedule runs nothing. It is not "
                    f"re-enabled automatically: to pause the flood pipeline set the repository "
                    f"variable FLOOD_PAUSED=true instead, which keeps this check meaningful; "
                    f"otherwise enable {wf} again in the Actions tab."
                )
                continue
            if state not in (ACTIVE, DISABLED_BY_GITHUB):
                report.find(f"{wf} is {state!r}, which this watchdog cannot fix.")
                continue
            gh.request("PUT", f"{path}/enable", ok=(204,))
        except alert.ApiError as e:
            report.find(f"could not check or enable {wf}: {e}")
            continue
        if state == DISABLED_BY_GITHUB:
            report.find(f"{wf} had been disabled by GitHub after 60 days without repository "
                        f"activity; re-enabled now. Runs it missed are not made up.")
        else:
            report.note(f"{wf} is active (enabled again, to reset the 60-day timer)")


def last_success(gh: alert.GitHub, report: Report, now: datetime) -> None:
    path = f"/repos/{gh.repo}/actions/workflows/{FLOOD_WORKFLOW}/runs"
    try:
        found = gh.get(path, event="schedule", status="success", per_page=1) or {}
    except alert.ApiError as e:
        report.find(f"could not list {FLOOD_WORKFLOW}'s runs: {e}")
        return
    runs = found.get("workflow_runs") or []
    if not runs:
        report.find(f"{FLOOD_WORKFLOW} has no successful scheduled run.")
        return
    started = _when(runs[0].get("run_started_at") or runs[0]["created_at"])
    age = now - started
    if age > timedelta(days=LAST_SUCCESS_MAX_DAYS):
        report.find(f"{FLOOD_WORKFLOW}'s last successful scheduled run started {age.days} days "
                    f"ago ({started:%Y-%m-%d}); it runs daily. {runs[0].get('html_url', '')}"
                    .strip())
    else:
        report.note(f"{FLOOD_WORKFLOW} last succeeded on schedule {started:%Y-%m-%d %H:%M} UTC")


# --- 2. the published layer --------------------------------------------------------


def _fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def freshness(report: Report, *, cdn_base: str, now: datetime,
              fetch: Callable[[str], bytes]) -> None:
    """How long ago the live flood layer was published. ROADMAP 10.1: alert
    when it is older than config.STALE_AFTER_DAYS.

    The live manifest is the one readers get, from CDN_BASE; data/manifest.json
    in git is what was committed, not what was published."""
    base = cdn_base.strip().rstrip("/")
    if not base or base == PLACEHOLDER_CDN:
        report.note(f"freshness not checked: CDN_BASE is {cdn_base!r}, not the R2 custom "
                    f"domain, so nothing has been published to check")
        return
    parts = urlsplit(base)
    if parts.scheme != "https" or not parts.netloc:
        report.find(f"CDN_BASE={cdn_base!r} is not an https:// URL; the live manifest cannot "
                    f"be checked")
        return
    url = f"{base}/manifest.json"
    try:
        manifest = json.loads(fetch(url))
        layer = next((x for x in manifest["layers"] if x.get("id") == LAYER_ID), None)
    except Exception as e:  # any failure to read what readers read is the finding
        report.find(f"could not read the live manifest {url}: {type(e).__name__}: {e}")
        return
    if layer is None:
        report.find(f"the live manifest {url} has no {LAYER_ID} layer")
        return
    updated = layer.get("updated")
    if not updated:
        report.note(f"freshness not checked: {LAYER_ID} has never been published "
                    f"(updated is null)")
        return
    try:
        published = _when(updated)
    except (TypeError, ValueError):
        report.find(f"{LAYER_ID} in the live manifest has updated={updated!r}, not a date")
        return
    age = now - published
    # Whole days, as the message says them: 45 days and some hours is not
    # "more than 45".
    if age.days > C.STALE_AFTER_DAYS:
        report.find(f"{LAYER_ID} was last published {age.days} days ago ({published:%Y-%m-%d}), "
                    f"more than STALE_AFTER_DAYS={C.STALE_AFTER_DAYS}: readers are looking at "
                    f"an old map. The flood pipeline's own issue, if open, says why.")
    else:
        report.note(f"{LAYER_ID} published {age.days} days ago ({published:%Y-%m-%d}), within "
                    f"{C.STALE_AFTER_DAYS}")


def check(gh: alert.GitHub, *, cdn_base: str, paused: bool, now: datetime,
          fetch: Callable[[str], bytes] = _fetch) -> Report:
    report = Report()
    keep_enabled(gh, report)
    last_success(gh, report, now)
    freshness(report, cdn_base=cdn_base, now=now, fetch=fetch)
    if paused:
        report.note(f"FLOOD_PAUSED is true: the daily schedule decides nothing. The freshness "
                    f"check still fires at {C.STALE_AFTER_DAYS} days, so a forgotten pause "
                    f"becomes loud.")
    return report


def summary_markdown(report: Report) -> str:
    lines = ["### Watchdog", ""]
    lines += [f"- **FINDING** {f}" for f in report.findings]
    lines += [f"- {n}" for n in report.notes]
    return "\n".join(lines + ["", ""])


# --- 3. the commit fallback -----------------------------------------------------------


def heartbeat_commit(gh: alert.GitHub, *, now: datetime, quiet_days: int) -> str | None:
    """An empty commit on the default branch if its last commit is older than
    `quiet_days`; else nothing. Returns the new commit's sha.

    Made with the git data API: the commit reuses its parent's tree, and the
    branch moves only if nobody pushed in between (force: false). A branch
    protection rule that refuses the bot raises ApiError, and the job fails:
    allow the bot, or set KEEPALIVE_COMMIT=false and rely on the other layers.
    """
    branch = gh.get(f"/repos/{gh.repo}")["default_branch"]
    head = gh.get(f"/repos/{gh.repo}/git/ref/heads/{branch}")["object"]["sha"]
    commit = gh.get(f"/repos/{gh.repo}/git/commits/{head}")
    last = _when(commit["committer"]["date"])
    quiet = now - last
    if quiet < timedelta(days=quiet_days):
        print(f"{branch} last had a commit {quiet.days} days ago ({last:%Y-%m-%d}); "
              f"nothing to do until {quiet_days}")
        return None
    _, made = gh.request("POST", f"/repos/{gh.repo}/git/commits", ok=(201,), body={
        "message": COMMIT_MESSAGE.format(days=quiet_days),
        "tree": commit["tree"]["sha"],
        "parents": [head],
    })
    gh.request("PATCH", f"/repos/{gh.repo}/git/refs/heads/{branch}", ok=(200,),
               body={"sha": made["sha"], "force": False})
    print(f"{branch} had no commit for {quiet.days} days; committed {made['sha']}")
    return made["sha"]


# --- CLI ----------------------------------------------------------------------------


def main(argv: list[str] | None = None, *, env=None, transport=None, sleep=None,
         fetch: Callable[[str], bytes] = _fetch,
         now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    ap = argparse.ArgumentParser(prog="watchdog.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="the weekly checks; exit 1 on any finding")
    chk.add_argument("--github-output", type=Path, metavar="PATH",
                     help="append findings=<JSON list> here")
    chk.add_argument("--summary", type=Path, metavar="PATH", help="append a markdown summary")
    sub.add_parser("keepalive", help="enable the watched workflows again")
    hb = sub.add_parser("heartbeat-commit",
                        help="an empty commit on the default branch after a quiet spell")
    hb.add_argument("--quiet-days", type=int, default=QUIET_DAYS, metavar="N")
    a = ap.parse_args([] if argv is None else argv)
    env = os.environ if env is None else env

    try:
        gh = alert.GitHub(env.get("GH_TOKEN", ""), env.get("GITHUB_REPOSITORY", ""),
                          api=env.get("GITHUB_API_URL", "https://api.github.com"),
                          transport=transport, **({"sleep": sleep} if sleep else {}))
        if a.command == "heartbeat-commit":
            if a.quiet_days < 1:
                ap.error("--quiet-days must be at least 1")
            heartbeat_commit(gh, now=now(), quiet_days=a.quiet_days)
            return 0
        if a.command == "keepalive":
            report = Report()
            keep_enabled(gh, report)
            # A failed call, or a workflow it could not enable, fails the job,
            # and flood.yml's alert opens its issue: a keepalive that quietly
            # stopped working is the failure ROADMAP 10.1 is about.
            for f in report.findings:
                print(f"::error::{f}", file=sys.stderr)
            return 1 if report.findings else 0
    except alert.ApiError as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1

    report = check(gh, cdn_base=env.get("CDN_BASE", ""),
                   paused=env.get("FLOOD_PAUSED", "").strip().lower() == "true",
                   now=now(), fetch=fetch)
    if a.github_output is not None:
        with Path(a.github_output).open("a") as f:
            f.write(f"findings={json.dumps(report.findings)}\n")
    if a.summary is not None:
        with Path(a.summary).open("a") as f:
            f.write(summary_markdown(report))
    print(f"\n{len(report.findings)} finding(s)")
    return 1 if report.findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
