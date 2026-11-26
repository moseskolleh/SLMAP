"""The workflows, checked from their YAML. ROADMAP 0.3, 3.2, 10.1, 10.3.

flood.yml and watchdog.yml run on a schedule with nobody watching. They hold
the Earth Engine key and the R2 keys, and they can open issues and commit. A
mistake in one shows only when it runs: an `if:` that lets a job run before
the pipeline exists, a key handed to a job that has no use for it, a secret
pasted into a shell script, a scheduled workflow nothing keeps alive. These
are the checks a review by eye misses.

Job conditions are not grepped, they are evaluated. `Expr` reads the part of
GitHub's expression language a job's `if:` uses, with GitHub's loose
equality, and `simulate` decides which jobs run for a trigger the way GitHub
does: in dependency order, a skipped job reported as skipped to the jobs
after it, and `success() &&` implied where no status function is named.
Anything it cannot read raises, so a condition it does not understand fails
here rather than passing.

actionlint (ci.yml's pipeline job) checks syntax, expressions and the shell
inside every run: block; these check what the workflows are for.
"""
from __future__ import annotations

import itertools
import math
import os
import re
import subprocess
from types import SimpleNamespace

import config as C
import publish as P
import pytest
import yaml
from flood import run as R
from ops import alert, watchdog

WORKFLOWS = C.ROOT / ".github" / "workflows"
ALL = sorted(p.name for p in WORKFLOWS.glob("*.yml"))

#: The scheduled workflows: unattended, credentialed, and inert until the
#: repository variable GEE_PROJECT is set.
PIPELINE = ("flood.yml", "watchdog.yml")

#: What lives in the data-pipeline environment. A job that reads any of it
#: must name the environment, and no other job may.
ENVIRONMENT = "data-pipeline"
EE_KEY = {"GEE_SERVICE_ACCOUNT_KEY"}
R2_KEYS = {"R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"}
ENVIRONMENT_VARS = {"GCS_STAGING_BUCKET", "R2_BUCKET", "R2_ENDPOINT"}

#: Least privilege, job by job. Every write is here for one reason: issues
#: for the alert jobs, actions to re-enable the schedules, contents to make
#: the keepalive commit.
PERMISSIONS = {
    ("flood.yml", "tick"): {"contents": "read"},
    ("flood.yml", "publish"): {"contents": "read"},
    ("flood.yml", "finalize"): {"contents": "read"},
    ("flood.yml", "keepalive"): {"actions": "write", "contents": "read"},
    ("flood.yml", "alert"): {"contents": "read", "issues": "write"},
    ("watchdog.yml", "watch"): {"actions": "write", "contents": "read"},
    ("watchdog.yml", "commit-fallback"): {"contents": "write"},
    ("watchdog.yml", "alert"): {"contents": "read", "issues": "write"},
}

ALERT_JOBS = {"flood.yml": alert.FLOOD_JOBS, "watchdog.yml": alert.WATCHDOG_JOBS}

#: The alert step's other inputs, by the names alert.main reads. Without
#: DRY a dry run whose dry publish passed would close the failure issue;
#: without ACTION a DONE tick would never close it; without CANARY a
#: canary's failure would be filed under the monthly run's title.
ALERT_INPUTS = {
    "flood.yml": {"ACTION": "needs.tick.outputs.action", "CANARY": "inputs.canary",
                  "DRY": "inputs.dry_run"},
    "watchdog.yml": {"FINDINGS": "needs.watch.outputs.findings"},
}

LOCK_INSTALL = "pip install --require-hashes -r pipeline/requirements-flood.txt"


def load(name: str) -> dict:
    doc = yaml.safe_load((WORKFLOWS / name).read_text())
    # YAML 1.1, which PyYAML follows, reads the bare key `on` as True.
    if True in doc:
        doc["on"] = doc.pop(True)
    return doc


def jobs(name: str) -> dict[str, dict]:
    return load(name)["jobs"]


def needs_of(job: dict) -> list[str]:
    n = job.get("needs", [])
    return [n] if isinstance(n, str) else list(n)


def run_steps(name: str):
    """(job id, step index, step) for every run: step of a workflow."""
    for jid, job in jobs(name).items():
        for i, step in enumerate(job.get("steps", [])):
            if "run" in step:
                yield jid, i, step


def commands(script: str) -> list[str]:
    """A run: script's lines, backslash continuations joined."""
    return [c.strip() for c in re.sub(r"\\\n\s*", " ", script).splitlines() if c.strip()]


def strings(value, path=()):
    """(path, string) for every string anywhere in a parsed YAML value."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(v, (*path, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from strings(v, (*path, i))


def referenced(job: dict, context: str) -> set[str]:
    return {m for _p, s in strings(job) for m in re.findall(rf"\b{context}\.(\w+)", s)}


# --- a GitHub expression evaluator, enough for job conditions ----------------------

_TOKEN = re.compile(r"""\s*(?:
    (?P<num>\d+(?:\.\d+)?)
  | (?P<str>'(?:[^']|'')*')
  | (?P<op>&&|\|\||==|!=|[!().])
  | (?P<name>[A-Za-z_][A-Za-z0-9_-]*)
)""", re.X)

STATUS_FUNCTIONS = {"success", "failure", "always", "cancelled"}


class Unset(dict):
    """The `vars` context: a variable nobody set reads as `default`, which
    GitHub documents as the empty string."""

    def __init__(self, values=(), default=""):
        super().__init__(values)
        self.default = default


class Expr:
    """One expression, parsed: literals, contexts and their properties, `!`,
    `==`, `!=`, `&&`, `||`, parentheses, and the four status functions."""

    def __init__(self, text: str):
        text = text.strip()
        if text.startswith("${{") and text.endswith("}}"):
            text = text[3:-2]
        self.text = text.strip()
        self.tokens, pos = [], 0
        while pos < len(self.text):
            m = _TOKEN.match(self.text, pos)
            if not m or m.end() == pos:
                raise ValueError(f"cannot read {self.text!r} at {self.text[pos:]!r}")
            self.tokens.append((m.lastgroup, m[m.lastgroup]))
            pos = m.end()
            while pos < len(self.text) and self.text[pos].isspace():
                pos += 1
        self.i = 0
        self.calls: set[str] = set()
        self.tree = self._or()
        if self.i != len(self.tokens):
            raise ValueError(f"cannot read {self.text!r}: stopped at token {self.i}")

    # parsing, lowest precedence first

    def _peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def _take(self, value=None):
        kind, v = self._peek()
        if value is not None and v != value:
            raise ValueError(f"{self.text!r}: expected {value!r}, found {v!r}")
        self.i += 1
        return kind, v

    def _or(self):
        node = self._and()
        while self._peek()[1] == "||":
            self._take()
            node = ("or", node, self._and())
        return node

    def _and(self):
        node = self._eq()
        while self._peek()[1] == "&&":
            self._take()
            node = ("and", node, self._eq())
        return node

    def _eq(self):
        node = self._not()
        while self._peek()[1] in ("==", "!="):
            op = self._take()[1]
            node = (op, node, self._not())
        return node

    def _not(self):
        if self._peek()[1] == "!":
            self._take()
            return ("not", self._not())
        return self._postfix()

    def _postfix(self):
        node = self._primary()
        while self._peek()[1] == ".":
            self._take()
            kind, name = self._take()
            if kind != "name":
                raise ValueError(f"{self.text!r}: a property name must follow '.'")
            node = ("prop", node, name)
        return node

    def _primary(self):
        kind, v = self._take()
        if v == "(":
            node = self._or()
            self._take(")")
            return node
        if kind == "str":
            return ("lit", v[1:-1].replace("''", "'"))
        if kind == "num":
            return ("lit", float(v))
        if kind == "name":
            if v in ("true", "false"):
                return ("lit", v == "true")
            if v == "null":
                return ("lit", None)
            if self._peek()[1] == "(":
                self._take("(")
                self._take(")")
                if v not in STATUS_FUNCTIONS:
                    raise ValueError(f"{self.text!r}: {v}() is not modelled here")
                self.calls.add(v)
                return ("call", v)
            return ("ctx", v)
        raise ValueError(f"{self.text!r}: unexpected {v!r}")

    # evaluating

    def evaluate(self, ctx: dict, status: dict):
        return self._ev(self.tree, ctx, status)

    def _ev(self, node, ctx, status):
        op = node[0]
        if op == "lit":
            return node[1]
        if op == "ctx":
            if node[1] not in ctx:
                raise ValueError(f"{self.text!r}: context {node[1]!r} is not modelled here")
            return ctx[node[1]]
        if op == "prop":
            obj = self._ev(node[1], ctx, status)
            if isinstance(obj, dict):
                return obj[node[2]] if node[2] in obj else getattr(obj, "default", None)
            return None
        if op == "call":
            return status[node[1]]
        if op == "not":
            return not truthy(self._ev(node[1], ctx, status))
        a = self._ev(node[1], ctx, status)
        if op == "and":
            return self._ev(node[2], ctx, status) if truthy(a) else a
        if op == "or":
            return a if truthy(a) else self._ev(node[2], ctx, status)
        b = self._ev(node[2], ctx, status)
        return loose_eq(a, b) if op == "==" else not loose_eq(a, b)


def _kind(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int | float):
        return "number"
    return "string" if isinstance(v, str) else "object"


def _number(v) -> float:
    kind = _kind(v)
    if kind in ("null", "bool", "number"):
        return float(v or 0)
    if kind == "string":
        try:
            return float(v.strip() or 0)
        except ValueError:
            return math.nan
    return math.nan


def loose_eq(a, b) -> bool:
    """GitHub's ==: strings compare ignoring case; values of different types
    are both converted to numbers first ('' and null are 0, a non-numeric
    string is NaN, which equals nothing)."""
    ka, kb = _kind(a), _kind(b)
    if ka == kb:
        return a.casefold() == b.casefold() if ka == "string" else a == b
    return _number(a) == _number(b)


def truthy(v) -> bool:
    if isinstance(v, float) and math.isnan(v):
        return False
    return bool(v)


def condition(job: dict) -> Expr:
    """A job's `if:`, as GitHub applies it: no `if:` means success(), and one
    that names no status function is ANDed with success()."""
    raw = job.get("if")
    if raw is None:
        return Expr("success()")
    e = Expr(str(raw).lower() if isinstance(raw, bool) else str(raw))
    return e if e.calls else Expr(f"success() && ({e.text})")


def ancestors(all_jobs: dict, jid: str) -> set[str]:
    out = set()
    for n in needs_of(all_jobs[jid]):
        out |= {n} | ancestors(all_jobs, n)
    return out


def simulate(workflow: dict, *, event: str, inputs: dict, vars: Unset,
             results: dict | None = None, outputs: dict | None = None,
             cancelled: frozenset[str] = frozenset()) -> dict[str, str]:
    """Each job's result for one trigger: 'skipped' if its `if:` is false,
    otherwise what `results` says it reports (default 'success'), with
    `outputs` as its outputs. `cancelled` names the jobs decided after
    someone cancelled the run."""
    all_jobs = workflow["jobs"]
    results, outputs = results or {}, outputs or {}
    done: dict[str, str] = {}
    pending = list(all_jobs)
    while pending:
        jid = next(j for j in pending if all(n in done for n in needs_of(all_jobs[j])))
        pending.remove(jid)
        up = ancestors(all_jobs, jid)
        status = {
            "success": all(done[n] == "success" for n in up) and jid not in cancelled,
            "failure": any(done[n] == "failure" for n in up),
            "always": True,
            "cancelled": jid in cancelled,
        }
        ctx = {
            "github": {"event_name": event, "ref": "refs/heads/main"},
            "inputs": inputs,
            "vars": vars,
            "needs": {n: {"result": done[n],
                          "outputs": {} if done[n] == "skipped" else outputs.get(n, {})}
                      for n in needs_of(all_jobs[jid])},
        }
        runs = truthy(condition(all_jobs[jid]).evaluate(ctx, status))
        done[jid] = results.get(jid, "success") if runs else "skipped"
    return done


def ran(done: dict[str, str]) -> set[str]:
    return {j for j, r in done.items() if r != "skipped"}


def triggers(workflow: dict):
    """(event, inputs) for every way the workflow can start: the schedule
    with no inputs, and a dispatch with every combination of its inputs."""
    on = workflow["on"]
    if "schedule" in on:
        yield "schedule", {}
    if "workflow_dispatch" in on:
        spec = (on["workflow_dispatch"] or {}).get("inputs") or {}
        for name, i in spec.items():
            assert i.get("type") == "boolean", f"input {name}: only booleans are modelled here"
        for values in itertools.product((False, True), repeat=len(spec)):
            yield "workflow_dispatch", dict(zip(spec, values, strict=True))


def test_the_evaluator_reads_expressions_as_github_does():
    """The proof below is only as good as this reading of the language."""
    status = {"success": True, "failure": False, "always": True, "cancelled": False}
    ctx = {"vars": Unset(), "inputs": {}, "github": {"event_name": "schedule"}, "needs": {}}

    def ev(text, **over):
        return Expr(text).evaluate({**ctx, **over}, status)

    assert ev("vars.ANYTHING == ''") is True  # an unset variable is ''
    assert ev("vars.X != '' && always()") is False
    assert ev("inputs.dry_run != true") is True  # a schedule has no inputs: null
    assert ev("inputs.dry_run != true", inputs={"dry_run": True}) is False
    assert ev("'TRUE' == 'true'") is True  # strings ignore case
    assert ev("'' == null") is True and ev("'1' == true") is True  # both become numbers
    assert ev("'abc' == 0") is False  # NaN equals nothing
    assert ev("false || 'x' && ''") == ""  # && binds tighter, and returns its operand
    assert ev("!cancelled() && (github.event_name != 'schedule' || true)") is True
    assert condition({"if": "needs.a.outputs.x == 'true'"}).text.startswith("success() &&")
    assert condition({"if": "always() && x"}).text == "always() && x"
    with pytest.raises(ValueError):
        Expr("contains(github.ref, 'main')")


# --- inert until configured -----------------------------------------------------------


def condition_vars(workflow: dict) -> list[str]:
    """Every variable a job condition reads, GEE_PROJECT excepted."""
    names = set()
    for job in workflow["jobs"].values():
        names |= set(re.findall(r"\bvars\.(\w+)", str(job.get("if", ""))))
    return sorted(names - {"GEE_PROJECT"})


@pytest.mark.parametrize("name", PIPELINE)
def test_nothing_runs_until_gee_project_is_set(name):
    """Merging these workflows changes nothing until the owner sets
    GEE_PROJECT: no job runs, so nothing is exported, uploaded, committed or
    opened as an issue, and no run fails and emails anyone. Proved for every
    trigger and input, with every other variable a condition reads unset,
    true, false or anything else, and with an unset variable read as ''
    (what GitHub documents) or as null."""
    wf = load(name)
    others = condition_vars(wf)
    seen = 0
    for event, inputs in triggers(wf):
        for unset in ("", None):
            for values in itertools.product((None, "true", "false", "x"), repeat=len(others)):
                vars_ = Unset({k: v for k, v in zip(others, values, strict=True)
                               if v is not None}, default=unset)
                for result in ("success", "failure"):
                    done = simulate(wf, event=event, inputs=inputs, vars=vars_,
                                    results=dict.fromkeys(wf["jobs"], result))
                    assert not ran(done), (
                        f"{name}: {sorted(ran(done))} would run with GEE_PROJECT unset "
                        f"({event}, inputs {inputs}, vars {dict(vars_)}). Start every job's "
                        f"`if:` with `vars.GEE_PROJECT != '' &&`."
                    )
                    seen += 1
    assert seen >= 4


def configured(**values) -> Unset:
    return Unset({"GEE_PROJECT": "slmap-ee", **values})


def test_flood_wakes_when_the_project_is_set():
    """The gate is not simply always false: once GEE_PROJECT is set, the
    schedule ticks, keeps the workflows alive and reports."""
    wf = load("flood.yml")
    done = simulate(wf, event="schedule", inputs={}, vars=configured(),
                    outputs={"tick": {"action": "wait", "built": "false", "canary": "false"}})
    assert ran(done) == {"tick", "keepalive", "alert"}


def test_watchdog_wakes_when_the_project_is_set():
    wf = load("watchdog.yml")
    assert ran(simulate(wf, event="schedule", inputs={}, vars=configured())) == {
        "watch", "commit-fallback", "alert"}
    off = configured(KEEPALIVE_COMMIT="false")
    assert ran(simulate(wf, event="schedule", inputs={}, vars=off)) == {"watch", "alert"}


def test_a_pause_holds_the_schedule_but_not_a_dispatch():
    """FLOOD_PAUSED=true stops the daily tick, so the first-run protocol can
    dispatch canaries and dry runs by hand while nothing runs on its own.
    The keepalive and the alert still run on the schedule."""
    wf = load("flood.yml")
    paused = configured(FLOOD_PAUSED="true")
    assert ran(simulate(wf, event="schedule", inputs={}, vars=paused)) == {"keepalive", "alert"}
    dispatch = {"force_export": False, "canary": True, "dry_run": False}
    assert "tick" in ran(simulate(wf, event="workflow_dispatch", inputs=dispatch, vars=paused))


# --- publish and finalize follow the tick -----------------------------------------------

BUILT = {"action": "process", "built": "true", "canary": "false"}
CANARY_BUILT = {**BUILT, "canary": "true"}
LIVE, NOT_LIVE = {"live": "true"}, {}


@pytest.mark.parametrize("event, inputs, tick, outputs, publish, published, expect", [
    # A month published, then marked done and cleaned up.
    ("schedule", {}, "success", BUILT, "success", LIVE, {"publish", "finalize"}),
    # A failed publish keeps the staged export: no marker, nothing deleted.
    ("schedule", {}, "success", BUILT, "failure", NOT_LIVE, {"publish"}),
    ("schedule", {}, "success", BUILT, "cancelled", NOT_LIVE, {"publish"}),
    # The manifest went live and only the prune after it failed (exit 6):
    # red, so it alerts, but the run is published and must be marked done.
    ("schedule", {}, "success", BUILT, "failure", LIVE, {"publish", "finalize"}),
    # Nothing built (DONE, WAIT, START): nothing to publish or finalize.
    ("schedule", {}, "success", {**BUILT, "built": "false"}, "success", LIVE, set()),
    # A tick that failed after building: its artefacts never ship.
    ("schedule", {}, "failure", BUILT, "success", LIVE, set()),
    # A canary is never published; finalize deletes what it staged.
    ("workflow_dispatch", {"canary": True}, "success", CANARY_BUILT, "success", NOT_LIVE,
     {"finalize"}),
    ("workflow_dispatch", {"canary": True}, "failure", CANARY_BUILT, "success", NOT_LIVE, set()),
    # A dry run checks what would ship; it writes no marker and deletes nothing.
    ("workflow_dispatch", {"dry_run": True}, "success", BUILT, "success", NOT_LIVE,
     {"publish"}),
    ("workflow_dispatch", {"dry_run": True}, "success", BUILT, "success", LIVE, {"publish"}),
    ("workflow_dispatch", {"canary": True, "dry_run": True}, "success", CANARY_BUILT,
     "success", NOT_LIVE, set()),
])
def test_publish_and_finalize_run_only_when_they_should(event, inputs, tick, outputs, publish,
                                                        published, expect):
    """finalize writes the done-marker and deletes the staged export, so it
    must follow a publish that put the manifest live, or a canary, and
    nothing else. A marker after a publish that never went live would mark a
    month done that readers never got; a delete after one would cost the
    export. And no marker after one that did go live leaves the run to be
    rebuilt every day, and exported again once the lifecycle rule has its
    files, for a failed clean-up of old versions."""
    wf = load("flood.yml")
    full = {"force_export": False, "canary": False, "dry_run": False, **inputs}
    done = simulate(wf, event=event, inputs=full if event != "schedule" else {},
                    vars=configured(), results={"tick": tick, "publish": publish},
                    outputs={"tick": outputs, "publish": published})
    assert ran(done) & {"publish", "finalize"} == expect, done


def test_finalize_never_follows_a_cancelled_run():
    """Whoever cancels a run wants it to stop, canary or not: nothing is
    marked done or deleted after that."""
    wf = load("flood.yml")
    later = frozenset({"publish", "finalize", "keepalive", "alert"})
    canary = {"force_export": False, "canary": True, "dry_run": False}
    done = simulate(wf, event="workflow_dispatch", inputs=canary, vars=configured(),
                    cancelled=later, outputs={"tick": CANARY_BUILT})
    assert done["tick"] == "success" and done["finalize"] == "skipped"
    done = simulate(wf, event="schedule", inputs={}, vars=configured(), cancelled=later,
                    results={"publish": "cancelled"}, outputs={"tick": BUILT})
    assert done["finalize"] == "skipped"
    assert done["alert"] != "skipped"  # a cancel is reported


def test_the_outputs_the_jobs_read_are_the_ones_run_py_writes():
    """publish and finalize run on tick's `built` and `canary`. Rename one in
    run.py and they would silently never run."""
    tick = SimpleNamespace(decision=None, built=False,
                           run=SimpleNamespace(canary=False, description="x"))
    written = set(R.outputs(tick))
    job = jobs("flood.yml")["tick"]
    read = set(re.findall(r"steps\.advance\.outputs\.(\w+)", str(job["outputs"])))
    assert read and read <= written, read - written


# --- secrets and privileges --------------------------------------------------------------


@pytest.mark.parametrize("name", PIPELINE)
def test_every_job_has_least_privilege(name):
    """The workflow grants nothing; each job asks for what it uses."""
    wf = load(name)
    assert wf.get("permissions") == {}, f"{name}: top-level `permissions: {{}}`"
    for jid, job in wf["jobs"].items():
        assert (name, jid) in PERMISSIONS, f"{name}: new job {jid}; add it to PERMISSIONS"
        assert job.get("permissions") == PERMISSIONS[(name, jid)], f"{name}: {jid}"


def test_the_earth_engine_key_and_the_r2_keys_never_share_a_job():
    """A job that held both could export from Earth Engine and publish to R2
    with nothing checked in between, and one leak would lose both."""
    holders = {}
    for name in PIPELINE:
        for jid, job in jobs(name).items():
            secrets = referenced(job, "secrets")
            assert not (secrets & EE_KEY and secrets & R2_KEYS), f"{name}: {jid} holds both"
            holders[(name, jid)] = secrets
    assert {k for k, s in holders.items() if s & EE_KEY} == {
        ("flood.yml", "tick"), ("flood.yml", "finalize")}
    assert {k for k, s in holders.items() if s & R2_KEYS} == {("flood.yml", "publish")}


@pytest.mark.parametrize("name", ALL)
def test_secrets_reach_only_the_step_that_uses_them(name):
    """A secret is read in one place: a step's env:, whole. Anywhere else (a
    job's env:, an action's with:, a script) it reaches more than needs it,
    or ends up inside a command line."""
    for jid, job in jobs(name).items():
        for path, s in strings(job):
            if "secrets." not in s:
                continue
            assert len(path) == 4 and path[0] == "steps" and path[2] == "env", (
                f"{name}: {jid} reads a secret at {path}; pass it in that step's env:")
            assert re.fullmatch(r"\$\{\{\s*secrets\.\w+\s*\}\}", s), f"{name}: {jid} {path}"


@pytest.mark.parametrize("name", PIPELINE)
def test_only_jobs_that_need_the_environment_enter_it(name):
    """data-pipeline holds the keys and is restricted to main. A job that
    reads its secrets or variables must name it, or they read as empty; a
    job that does not must not, or it could read them."""
    for jid, job in jobs(name).items():
        needs_env = bool((referenced(job, "secrets") & (EE_KEY | R2_KEYS))
                         | (referenced(job, "vars") & ENVIRONMENT_VARS))
        assert (job.get("environment") == ENVIRONMENT) == needs_env, f"{name}: {jid}"


@pytest.mark.parametrize("name", ALL)
def test_no_expression_is_pasted_into_a_script(name):
    """`${{ }}` inside run: is substituted into the script text before bash
    sees it, so a value with a quote or `$(...)` in it runs as code, and a
    secret lands in the script. Every value goes through env:."""
    for jid, i, step in run_steps(name):
        assert "${{" not in step["run"], f"{name}: {jid} step {i}"


@pytest.mark.parametrize("name", PIPELINE)
def test_only_the_schedule_and_a_person_start_a_pipeline(name):
    """No pull_request: code from a fork must never run where the keys are.
    No workflow_run: a red web lint must not block a month's data."""
    assert set(load(name)["on"]) == {"schedule", "workflow_dispatch"}


@pytest.mark.parametrize("name", ALL)
def test_no_workflow_runs_untrusted_code_with_secrets(name):
    """pull_request_target and workflow_run run with the repository's secrets
    on events a fork can cause."""
    assert not set(load(name)["on"]) & {"pull_request_target", "workflow_run"}


@pytest.mark.parametrize("name", PIPELINE)
def test_every_checkout_drops_its_token(name):
    """With persist-credentials left on, the job's token stays in .git/config
    for every later step, and anything they install, to read."""
    for jid, job in jobs(name).items():
        for step in job.get("steps", []):
            if step.get("uses", "").startswith("actions/checkout@"):
                assert (step.get("with") or {}).get("persist-credentials") is False, jid


# --- shape ------------------------------------------------------------------------


@pytest.mark.parametrize("name", PIPELINE)
def test_every_job_has_a_timeout_and_a_pinned_runner(name):
    """A hang becomes a failure, and so an alert, instead of six hours of a
    runner and silence. The image is pinned so that its retirement is a
    dated, loud change rather than a surprise under the lock's wheels."""
    for jid, job in jobs(name).items():
        assert isinstance(job.get("timeout-minutes"), int), jid
        assert job.get("runs-on") == "ubuntu-24.04", jid


@pytest.mark.parametrize("name", ALL)
def test_every_script_runs_under_pipefail(name):
    """GitHub's implicit shell is `bash -e {0}`: no pipefail, so
    `check | tee` passes whatever check does. `shell: bash` adds it."""
    wf = load(name)
    for jid, i, step in run_steps(name):
        job = wf["jobs"][jid]
        shell = (step.get("shell")
                 or job.get("defaults", {}).get("run", {}).get("shell")
                 or wf.get("defaults", {}).get("run", {}).get("shell"))
        assert shell == "bash", f"{name}: {jid} step {i} runs under {shell!r}"


@pytest.mark.parametrize("name", ALL)
def test_schedules_are_off_the_hour(name):
    """GitHub delays and drops scheduled runs at the top of the hour."""
    for entry in (load(name)["on"].get("schedule") or []):
        minute = entry["cron"].split()[0]
        assert minute.isdigit() and 0 < int(minute) < 60, entry["cron"]


@pytest.mark.parametrize("name", PIPELINE)
def test_pipelines_install_only_the_hashed_lock(name):
    """What runs unattended is what pipeline-geo tested, byte for byte, and
    the jobs that alert install nothing at all: they must work when PyPI or
    the lock is what broke."""
    for jid, _i, step in run_steps(name):
        for cmd in commands(step["run"]):
            if re.search(r"\bpip3? install\b", cmd):
                assert cmd == LOCK_INSTALL, f"{name}: {jid}: {cmd}"
    for jid, job in jobs(name).items():
        script = " ".join(s.get("run", "") for s in job.get("steps", []))
        if "pipeline/ops/" in script:
            assert not re.search(r"\bpip3?\s", script), jid
            assert not any("setup-python" in s.get("uses", "") for s in job["steps"]), jid


def test_every_scheduled_workflow_is_kept_alive():
    """GitHub disables a scheduled workflow after 60 quiet days. One that
    watchdog.WATCHED does not name is one nothing re-enables or checks."""
    scheduled = {n for n in ALL if "schedule" in load(n)["on"]}
    assert scheduled == set(watchdog.WATCHED)
    keepalive = " ".join(s.get("run", "") for s in jobs("flood.yml")["keepalive"]["steps"])
    assert "pipeline/ops/watchdog.py keepalive" in keepalive
    check = " ".join(s.get("run", "") for s in jobs("watchdog.yml")["watch"]["steps"])
    assert "pipeline/ops/watchdog.py check" in check


@pytest.mark.parametrize("name", PIPELINE)
def test_no_job_can_fail_without_an_alert(name):
    """The alert job waits on every other job and is told each one's result,
    under the names alert.py reads. A job added without that would fail in
    silence."""
    all_jobs = jobs(name)
    job = all_jobs["alert"]
    assert set(needs_of(job)) == set(all_jobs) - {"alert"}
    assert str(job["if"]).replace(" ", "").endswith("&&always()")
    (step,) = [s for s in job["steps"] if "run" in s]
    pipeline = name.removesuffix(".yml")
    assert step["run"].strip() == f"python3 pipeline/ops/alert.py {pipeline}"
    expected = ALERT_JOBS[name]
    assert set(expected) == set(all_jobs) - {"alert"}
    for jid, var in expected.items():
        assert re.fullmatch(rf"\$\{{\{{\s*needs\.{jid}\.result\s*\}}\}}", step["env"][var]), var
    # Who to tell, how, and the dead-man's switch for this pipeline.
    env = step["env"]
    assert env["GH_TOKEN"].replace(" ", "") == "${{github.token}}"
    assert env["MENTION"].replace(" ", "") == "${{vars.ALERT_MENTION}}"
    hc = f"HC_{pipeline.upper()}_PING_URL"
    assert env["HC"].replace(" ", "") == f"${{{{secrets.{hc}}}}}"
    # What alert.py classifies the run by.
    for var, expr in ALERT_INPUTS[name].items():
        assert env.get(var, "").replace(" ", "") == f"${{{{{expr}}}}}", var


def test_the_findings_the_alert_reads_are_the_ones_watchdog_writes():
    """watchdog.py check writes `findings=` to the check step's output; the
    watch job must pass that key on, or alert.py sees no findings and closes
    the issue on a run that found something."""
    watch = jobs("watchdog.yml")["watch"]
    (check,) = [s for s in watch["steps"] if s.get("id") == "check"]
    assert "--github-output" in check["run"]
    assert watch["outputs"]["findings"].replace(" ", "") == "${{steps.check.outputs.findings}}"


# --- pins and publishers --------------------------------------------------------------

USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+?)@(\S+)(.*)$")


def test_every_action_is_pinned_to_a_commit():
    """A tag can be moved by whoever controls the action; a commit cannot.
    The comment says which release the commit is, and one action has one
    pin across every workflow, so the jobs that build, publish and alert run
    the same code ci.yml tested."""
    pins: dict[str, set[str]] = {}
    for name in ALL:
        for line in (WORKFLOWS / name).read_text().splitlines():
            m = USES.match(line)
            if not m or m[1].startswith(("./", "docker://")):
                continue
            action, ref, rest = m[1], m[2], m[3]
            assert re.fullmatch(r"[0-9a-f]{40}", ref), f"{name}: {action}@{ref} is not a commit"
            assert re.fullmatch(r"\s+#\s*v\d+(\.\d+)*\s*", rest), f"{name}: {line.strip()}"
            pins.setdefault(action, set()).add(ref)
    assert {"actions/checkout", "actions/setup-python"} <= set(pins)
    assert all(len(shas) == 1 for shas in pins.values()), pins


def test_one_publisher_until_the_manifest_merge_exists():
    """publish.py builds the manifest it uploads from the copy in git, not
    from the live one. A second job that publishes for real (6.3's monthly
    stats, say) would upload a manifest without the flood layer's url,
    downloads and updated, and the map would lose the layer. Until publish.py
    merges the live manifest (ROADMAP 3.2, out of scope here), there is one
    publisher, in the group every future publisher must join."""
    real = []
    for name in ALL:
        for jid, _i, step in run_steps(name):
            for cmd in commands(step["run"]):
                if "pipeline/publish.py" in cmd and "--dry-run" not in cmd:
                    real.append((name, jid))
    assert real == [("flood.yml", "publish")], (
        f"{real}: only one job may run publish.py for real until publish.py merges the "
        f"live manifest instead of overwriting it from git"
    )
    group = jobs("flood.yml")["publish"]["concurrency"]
    assert group == {"group": "slmap-manifest-writer", "cancel-in-progress": False}


# --- what the scripts do with the dispatch inputs ------------------------------------------

FLOOD = load("flood.yml")


def _step_env(step: dict, inputs: dict) -> dict[str, str]:
    """A step's env: as GitHub renders it for these inputs: a boolean input
    as 'true' or 'false', an absent one (the schedule) as ''. Anything else
    (a secret, runner.temp) becomes a stand-in value."""
    out = {}
    for k, v in (step.get("env") or {}).items():
        m = re.fullmatch(r"\$\{\{\s*inputs\.(\w+)\s*\}\}", str(v))
        if m:
            out[k] = "" if inputs.get(m[1]) is None else str(inputs[m[1]]).lower()
        else:
            out[k] = "x"
    return out


def _run_step(tmp_path, step: dict, inputs: dict, *, exit_code: int = 0):
    """Run a step's script under bash -eo pipefail, as `shell: bash` does,
    with python3 replaced by a recorder that exits `exit_code`. Returns the
    arguments it was given, the script's exit status, and what it wrote to
    GITHUB_OUTPUT."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    log, output = tmp_path / "argv", tmp_path / "github_output"
    for f in (log, output):
        f.unlink(missing_ok=True)
    fake = bin_ / "python3"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{log}"\nexit {exit_code}\n')
    fake.chmod(0o755)
    env = {**os.environ, **_step_env(step, inputs), "PATH": f"{bin_}:{os.environ['PATH']}",
           "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
                          env=env, cwd=tmp_path, check=False)
    argv = log.read_text().splitlines() if log.exists() else []
    return argv, done.returncode, output.read_text() if output.exists() else ""


def _argv(tmp_path, step: dict, inputs: dict, script: str) -> list[str]:
    """The arguments `script` was run with by the step, which must succeed."""
    argv, code, _ = _run_step(tmp_path, step, inputs)
    assert code == 0
    assert argv[0] == script, argv
    return argv[1:]


def _named(jid: str, name: str) -> dict:
    (step,) = [s for s in jobs("flood.yml")[jid]["steps"] if s.get("name") == name]
    return step


@pytest.mark.parametrize("event, inputs", list(triggers(FLOOD)))
def test_the_dispatch_inputs_reach_the_commands(tmp_path, event, inputs):
    """A dry run publishes nothing and a canary is never the country run:
    these flags are all that says so. Drop the publish step's --dry-run line
    and rollout step 7's dry run switches the live manifest; drop the
    advance step's --canary line and a canary dispatch runs the country
    export, says canary=false, and is published and marked done."""
    dry, canary, force = (inputs.get(k) is True for k in ("dry_run", "canary", "force_export"))
    adv = _argv(tmp_path, _named("tick", "Advance"), inputs, "pipeline/flood/run.py")
    assert adv[0] == "advance"
    assert ("--dry-run" in adv) == dry, adv
    assert ("--canary" in adv) == canary and ("--wait-minutes" in adv) == canary, adv
    assert ("--force-export" in adv) == force, adv
    pub = _argv(tmp_path, _named("publish", "Publish"), inputs, "pipeline/publish.py")
    assert ("--dry-run" in pub) == dry, pub


@pytest.mark.parametrize("dry", [False, True])
@pytest.mark.parametrize("code", [0, 1, 3, 4, 5, P.EXIT_LIVE_PRUNE_FAILED])
def test_publish_says_live_exactly_when_the_manifest_went_live(tmp_path, code, dry):
    """finalize runs on the publish step's `live` output, not on its result.
    publish.py exits 0 or EXIT_LIVE_PRUNE_FAILED only after the new manifest
    is live; every other code is before the switch, or leaves it uncertain,
    and a dry run switches nothing. The step still fails as publish.py did,
    so a failed prune alerts."""
    inputs = {"force_export": False, "canary": False, "dry_run": dry}
    _, status, output = _run_step(tmp_path, _named("publish", "Publish"), inputs,
                                  exit_code=code)
    assert status == code
    live = not dry and code in (0, P.EXIT_LIVE_PRUNE_FAILED)
    assert output.splitlines() == (["live=true"] if live else [])


def test_publish_checks_the_bytes_and_tick_checks_them_with_no_keys():
    """The artefacts cross jobs as a workflow artifact: publish uploads only
    the bytes tick built and checked, and tick checks them with publish.py's
    credential-free checks before any key is in play."""
    steps = jobs("flood.yml")["publish"]["steps"]
    names = [s.get("name") for s in steps]
    check = names.index("Check these are the bytes tick checked")
    assert "if" not in steps[check]
    assert "sha256sum --check --strict ../handoff/SHA256SUMS" in steps[check]["run"]
    assert check < names.index("Publish")
    tick = jobs("flood.yml")["tick"]["steps"]
    i = next(i for i, s in enumerate(tick) if any(
        c.startswith("python3 pipeline/publish.py --dry-run --fail-on-orphans")
        for c in commands(s.get("run", ""))))
    assert tick[i].get("if") == "steps.advance.outputs.built == 'true'"
    assert i < next(i for i, s in enumerate(tick) if s.get("name") == "Keep the artefacts")


def test_an_older_run_is_refused_before_the_r2_keys_are_used():
    """'Re-run failed jobs' on an older run would put its artefacts and its
    commit's manifest over whatever a later run has published since. The
    check reads only the public manifest, so it runs keyless, after the
    bytes are checked and before Publish; on every real publish, and not on
    a dry run, which switches nothing."""
    steps = jobs("flood.yml")["publish"]["steps"]
    names = [s.get("name") for s in steps]
    guard = names.index("Refuse to put an older run back live")
    assert names.index("Check these are the bytes tick checked") < guard < names.index("Publish")
    step = steps[guard]
    assert commands(step["run"]) == [
        "python3 pipeline/flood/run.py check-publishable --handoff pipeline/handoff/handoff.json"]
    assert "env" not in step
    assert step["if"] == "inputs.dry_run != true"
    for inputs, runs in (({}, True), ({"dry_run": False}, True), ({"dry_run": True}, False)):
        status = {"success": True, "failure": False, "always": True, "cancelled": False}
        assert truthy(Expr(step["if"]).evaluate({"inputs": inputs}, status)) is runs
