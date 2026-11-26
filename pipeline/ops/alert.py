#!/usr/bin/env python3
"""One GitHub issue per pipeline: opened when a scheduled run fails, commented
on while it keeps failing, closed when the pipeline really recovers.
ROADMAP 10.1, 10.3.

    python3 pipeline/ops/alert.py flood       # flood.yml's `alert` job
    python3 pipeline/ops/alert.py watchdog    # watchdog.yml's `alert` job

A silent pipeline failure is worse than a loud one: if a monthly run fails,
someone must find out that week, not next quarter. The workflow's own failure
email reaches whoever last edited the schedule, and after an automated
re-enable it may reach the token's actor instead. An issue reaches everyone
watching the repository, carries an @mention of ALERT_MENTION, and stays open
until the problem is gone.

What a run's job results mean (classify_flood, classify_watchdog):

  fail      a job failed or was cancelled (a timeout reports as one of the
            two), or the watchdog found something. Open the issue, or comment
            on the one already open.
  recover   the pipeline did its job: it published, or found the layer
            already published (DONE, which only a successful publish can
            make true). Close the issue. A WAIT, a START or a dry run proves
            nothing about whatever failed, so it closes nothing.
  none      nothing to report either way.

Every outcome but fail pings a healthchecks.io URL if one is set, the one
channel that hears about GitHub running nothing at all.

Stdlib only, with no pip install before it and nothing imported from the rest
of the pipeline: this has to work when PyPI, the lock or the pipeline's own
code is what broke. If it cannot reach GitHub it exits 1, so the run is red
and GitHub's own email still goes out.

Inputs come from the environment, never from `${{ }}` inside a script: every
value is set by the workflow under `env:`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

LABEL = "pipeline-failure"
LABEL_COLOUR = "b60205"
LABEL_DESCRIPTION = "A scheduled pipeline run failed. Opened and closed by pipeline/ops/alert.py."

FLOOD_TITLE = "Pipeline failing: flood-frequency"
CANARY_TITLE = "Canary failing: flood-frequency"
WATCHDOG_TITLE = "Watchdog: pipeline health"

#: Where each issue sends the person who reads it (docs/runbook.md, ROADMAP 10.7).
RUNBOOK = "docs/runbook.md"
ANCHORS = {
    FLOOD_TITLE: "pipeline-failing-flood-frequency",
    CANARY_TITLE: "canary-failing-flood-frequency",
    WATCHDOG_TITLE: "watchdog-pipeline-health",
}

#: The jobs of flood.yml and watchdog.yml whose results decide the outcome,
#: and the environment variable the workflow passes each one in.
#: test_workflows.py holds both workflows to these.
FLOOD_JOBS = {"tick": "TICK", "publish": "PUBLISH", "finalize": "FINALIZE",
              "keepalive": "KEEPALIVE"}
WATCHDOG_JOBS = {"watch": "WATCH", "commit-fallback": "COMMIT"}

#: Job results that mean something went wrong. GitHub reports a job that hit
#: timeout-minutes as one of these, so a hang alerts too.
BAD = frozenset({"failure", "cancelled"})

#: An open issue older than this gets a reminder from the weekly watchdog.
NAG_AFTER_DAYS = 7

#: A 5xx or a dropped connection is retried this many times, after these waits
#: in seconds. GitHub's API has bad minutes; an alert lost to one is the
#: failure this module exists to prevent.
RETRY_WAITS = (5, 15, 45)

TIMEOUT_S = 30

#: A GitHub login: what may be assigned. A team (`org/team`) is mentioned only.
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
_TEAM = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")


class ApiError(RuntimeError):
    """GitHub answered with a status the caller did not expect, could not be
    reached after every retry, or the job did not say how to reach it."""

    def __init__(self, message: str, status: int | None = None):
        self.status = status
        super().__init__(message)

    @classmethod
    def answered(cls, method: str, path: str, status: int | None, detail: str) -> ApiError:
        said = "unreachable" if status is None else str(status)
        return cls(f"{method} {path}: {said} {detail}".strip(), status)


# --- deciding -----------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    kind: str  # "fail" | "recover" | "none"
    title: str
    why: str


def classify_flood(results: dict[str, str], action: str, canary: bool, dry: bool) -> Outcome:
    """What one flood.yml run means for its issue. ROADMAP 10.3.

    A canary has its own issue, so a broken canary never hides behind a
    healthy monthly run, nor closes the monthly run's issue by succeeding.
    """
    title = CANARY_TITLE if canary else FLOOD_TITLE
    bad = sorted(job for job, r in results.items() if r in BAD)
    if bad:
        return Outcome("fail", title, ", ".join(f"{j} {results[j]}" for j in bad))
    if canary:
        # A canary's whole job is tick (export, wait, build, check) and
        # finalize (delete what it staged); it never publishes.
        if results.get("tick") == "success" and results.get("finalize") == "success":
            return Outcome("recover", title, "the canary built, checked and cleaned up")
        return Outcome("none", title, "the canary did not run to the end")
    if dry:
        return Outcome("none", title, "a dry run publishes nothing, so it proves nothing")
    if results.get("publish") == "success":
        return Outcome("recover", title, "published")
    if action == "done" and results.get("tick") == "success":
        # DONE means the done-marker exists, and only finalize writes it, after
        # a publish succeeded. A collect that is still broken is never DONE.
        return Outcome("recover", title, "the layer is published and current (DONE)")
    return Outcome("none", title, f"nothing published or confirmed yet ({action or 'no decision'})")


def classify_watchdog(results: dict[str, str], findings: list[str]) -> Outcome:
    """What one watchdog.yml run means for its issue. ROADMAP 10.1."""
    bad = sorted(job for job, r in results.items() if r in BAD)
    if findings or bad:
        parts = [f"{len(findings)} finding(s)"] if findings else []
        parts += [f"{j} {results[j]}" for j in bad]
        return Outcome("fail", WATCHDOG_TITLE, ", ".join(parts))
    if results.get("watch") == "success":
        return Outcome("recover", WATCHDOG_TITLE, "every check passed")
    return Outcome("none", WATCHDOG_TITLE, "the checks did not run")


def parse_findings(raw: str) -> list[str]:
    """The watch job's findings output: a JSON list of strings. Anything else
    is itself a finding, never a reason to stay quiet."""
    if not raw.strip():
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return [f"the watch job's findings were not JSON: {raw[:200]!r}"]
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        return [f"the watch job's findings were not a list of strings: {raw[:200]!r}"]
    return value


# --- GitHub -------------------------------------------------------------------

Transport = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None,
                     timeout: float) -> tuple[int, bytes]:
    """One HTTP request. An HTTP error status is an answer and is returned;
    a connection that failed raises."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class GitHub:
    """The few REST calls the alerting and the watchdog make, with retries.

    `transport` is urllib_transport in production and fakes.FakeGitHub in
    tests; `sleep` is time.sleep, or a recorder.
    """

    def __init__(self, token: str, repo: str, *, api: str = "https://api.github.com",
                 transport: Transport | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        if not token:
            raise ApiError("GH_TOKEN is unset: the job must pass github.token in env:")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
            raise ApiError(f"GITHUB_REPOSITORY {repo!r} is not owner/name")
        self.repo = repo
        self.api = api.rstrip("/")
        self._token = token
        self._transport = transport or urllib_transport
        self._sleep = sleep

    def request(self, method: str, path: str, *, query: dict | None = None,
                body: dict | None = None, ok: tuple[int, ...] = (200, 201, 204)):
        """(status, decoded JSON or None). A status outside `ok` raises
        ApiError; a 5xx or a failed connection is retried first."""
        url = self.api + path + ("?" + urllib.parse.urlencode(query) if query else "")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "slmap-pipeline-ops",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        for attempt in range(len(RETRY_WAITS) + 1):
            try:
                status, raw = self._transport(method, url, headers, data, TIMEOUT_S)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                status, raw, why = None, b"", f"{type(e).__name__}: {e}"
            else:
                why = _message(raw)
                if status < 500:
                    break
            if attempt < len(RETRY_WAITS):
                print(f"  {method} {path}: {status or why}; retrying in "
                      f"{RETRY_WAITS[attempt]} s", file=sys.stderr)
                self._sleep(RETRY_WAITS[attempt])
        else:
            raise ApiError.answered(method, path, status, why)
        if status not in ok:
            raise ApiError.answered(method, path, status, why)
        return status, (json.loads(raw) if raw.strip() else None)

    def get(self, path: str, **query):
        return self.request("GET", path, query=query or None)[1]

    # --- issues ---

    def ensure_label(self) -> None:
        """The label every alert issue carries. 422 means it already exists."""
        self.request("POST", f"/repos/{self.repo}/labels", ok=(201, 422), body={
            "name": LABEL, "color": LABEL_COLOUR, "description": LABEL_DESCRIPTION,
        })

    def open_issues(self) -> list[dict]:
        found = self.get(f"/repos/{self.repo}/issues", labels=LABEL, state="open",
                         per_page=100) or []
        # The issues endpoint lists pull requests too.
        return [i for i in found if "pull_request" not in i]

    def find_open(self, title: str) -> dict | None:
        """The open alert issue with exactly this title, the oldest if a
        person opened a second by hand."""
        same = [i for i in self.open_issues() if i.get("title") == title]
        return min(same, key=lambda i: i["number"]) if same else None

    def create(self, title: str, body: str, assignee: str | None) -> dict:
        payload = {"title": title, "body": body, "labels": [LABEL]}
        if assignee:
            payload["assignees"] = [assignee]
        status, issue = self.request("POST", f"/repos/{self.repo}/issues", body=payload,
                                     ok=(201, 422) if assignee else (201,))
        if status == 422:
            # An ALERT_MENTION who cannot be assigned here (not a collaborator,
            # a typo) must not cost the alert: open it unassigned. The body
            # still mentions them.
            print(f"  could not assign {assignee}; opening the issue unassigned",
                  file=sys.stderr)
            del payload["assignees"]
            _, issue = self.request("POST", f"/repos/{self.repo}/issues", body=payload,
                                    ok=(201,))
        return issue

    def comment(self, number: int, body: str) -> None:
        self.request("POST", f"/repos/{self.repo}/issues/{number}/comments", body={"body": body},
                     ok=(201,))

    def close(self, number: int, body: str) -> None:
        self.comment(number, body)
        self.request("PATCH", f"/repos/{self.repo}/issues/{number}",
                     body={"state": "closed", "state_reason": "completed"}, ok=(200,))


def _message(raw: bytes) -> str:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return raw[:200].decode("utf-8", "replace")
    return str(value.get("message", "")) if isinstance(value, dict) else ""


# --- reporting ----------------------------------------------------------------


@dataclass(frozen=True)
class Who:
    """ALERT_MENTION, as written in the repository variable: `@login`,
    `login` or `@org/team`. A login is assigned and mentioned; a team only
    mentioned; anything else is ignored, said so, and never sent to GitHub."""

    mention: str = ""
    assignee: str | None = None

    @classmethod
    def parse(cls, raw: str) -> Who:
        name = raw.strip().removeprefix("@")
        if not name:
            return cls()
        if _LOGIN.fullmatch(name):
            return cls(f"@{name}", name)
        if _TEAM.fullmatch(name):
            return cls(f"@{name}", None)
        print(f"  ALERT_MENTION {raw!r} is not a GitHub login or team; mentioning no one",
              file=sys.stderr)
        return cls()


def run_url(env) -> str:
    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    repo, run = env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_RUN_ID", "")
    url = f"{server}/{repo}/actions/runs/{run}"
    attempt = env.get("GITHUB_RUN_ATTEMPT", "")
    return url + (f"/attempts/{attempt}" if attempt and attempt != "1" else "")


def runbook_url(env, title: str) -> str:
    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{env.get('GITHUB_REPOSITORY', '')}/blob/HEAD/{RUNBOOK}#{ANCHORS[title]}"


def _results_table(results: dict[str, str]) -> str:
    rows = "\n".join(f"| {job} | {r or 'not run'} |" for job, r in results.items())
    return f"| job | result |\n|---|---|\n{rows}"


def _ping(url: str, fetch) -> None:
    """Tell healthchecks.io this run happened. Never fatal, and the URL, which
    is the whole secret, is never printed."""
    if not url:
        return
    if not url.startswith("https://"):
        print("::warning::the healthchecks ping URL is not https://; not pinged")
        return
    try:
        fetch(url)
    except Exception as e:  # a dead-man's switch must never page anyone itself
        print(f"::warning::healthchecks ping failed ({type(e).__name__})")
    else:
        print("pinged healthchecks")


def _urlopen(url: str) -> None:
    with urllib.request.urlopen(url, timeout=10) as r:
        r.read()


def report(gh: GitHub, outcome: Outcome, *, details: str, who: Who, env) -> int | None:
    """Act on one outcome. Returns the number of the issue opened or
    commented on, if any."""
    url = run_url(env)
    if outcome.kind == "fail":
        gh.ensure_label()
        issue = gh.find_open(outcome.title)
        if issue is None:
            body = "\n\n".join(x for x in [
                who.mention,
                f"**{outcome.title}**: {outcome.why}.",
                f"Run: {url}",
                details,
                f"What this means and what to do: {runbook_url(env, outcome.title)}",
                "This issue stays open until the pipeline recovers, and each run that "
                "fails meanwhile adds a comment. Recovery closes it.",
            ] if x)
            issue = gh.create(outcome.title, body, who.assignee)
            print(f"opened issue #{issue['number']}: {outcome.title}")
        else:
            gh.comment(issue["number"],
                       f"Failed again: {outcome.why}.\n\nRun: {url}\n\n{details}")
            print(f"commented on issue #{issue['number']}: {outcome.title}")
        return issue["number"]
    if outcome.kind == "recover":
        issue = gh.find_open(outcome.title)
        if issue is not None:
            gh.close(issue["number"], f"Recovered: {outcome.why}.\n\nRun: {url}")
            print(f"closed issue #{issue['number']}: {outcome.why}")
        else:
            print(f"no open issue to close; {outcome.why}")
        return None
    print(f"nothing to report: {outcome.why}")
    return None


def nag(gh: GitHub, *, who: Who, env, now: datetime, skip: int | None) -> list[int]:
    """Remind whoever is mentioned of every alert issue open longer than
    NAG_AFTER_DAYS. Once a week, from the watchdog, so an issue nobody acted
    on does not just sit there."""
    nagged = []
    for issue in gh.open_issues():
        if issue["number"] == skip:
            continue
        opened = datetime.fromisoformat(issue["created_at"])
        days = (now - opened).days
        if days < NAG_AFTER_DAYS:
            continue
        lead = f"{who.mention}: still" if who.mention else "Still"
        gh.comment(issue["number"], f"{lead} open after {days} days. Watchdog run: "
                                    f"{run_url(env)}")
        nagged.append(issue["number"])
        print(f"reminded issue #{issue['number']} ({days} days open)")
    return nagged


def main(argv: list[str] | None = None, *, env=None, transport: Transport | None = None,
         sleep: Callable[[float], None] = time.sleep, fetch=_urlopen,
         now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    ap = argparse.ArgumentParser(prog="alert.py", description=__doc__.splitlines()[0])
    ap.add_argument("pipeline", choices=("flood", "watchdog"))
    a = ap.parse_args([] if argv is None else argv)
    env = os.environ if env is None else env

    def flag(name: str) -> bool:
        return env.get(name, "").strip().lower() == "true"

    who = Who.parse(env.get("MENTION", ""))
    if a.pipeline == "flood":
        results = {job: env.get(var, "") for job, var in FLOOD_JOBS.items()}
        action = env.get("ACTION", "").strip().lower()
        outcome = classify_flood(results, action, canary=flag("CANARY"), dry=flag("DRY"))
        details = (f"Decision: **{action.upper() or 'none'}** (the tick job's step summary says "
                   f"why)\n\n{_results_table(results)}")
    else:
        results = {job: env.get(var, "") for job, var in WATCHDOG_JOBS.items()}
        findings = parse_findings(env.get("FINDINGS", ""))
        outcome = classify_watchdog(results, findings)
        details = "\n".join(f"- {f}" for f in findings)
        details = (details + "\n\n" if details else "") + _results_table(results)
    print(f"{a.pipeline}: {outcome.kind} ({outcome.why})")

    try:
        gh = GitHub(env.get("GH_TOKEN", ""), env.get("GITHUB_REPOSITORY", ""),
                    api=env.get("GITHUB_API_URL", "https://api.github.com"),
                    transport=transport, sleep=sleep)
        handled = report(gh, outcome, details=details, who=who, env=env)
        if a.pipeline == "watchdog":
            nag(gh, who=who, env=env, now=now(), skip=handled)
    except ApiError as e:
        print(f"::error::COULD NOT ALERT: {e}. The run is marked failed so that GitHub's "
              f"own notification still goes out.", file=sys.stderr)
        return 1
    if outcome.kind != "fail":
        _ping(env.get("HC", ""), fetch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
