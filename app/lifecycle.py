"""End-to-end lifecycle scenarios: ordered steps that exercise every part of the system.

A scenario file (scenarios/*.toml):

    name = "full"
    description = "..."
    [[steps]]
    kind = "doctor"                        # component checks; fails on any `fail` (warnings allowed)
    skip = ["container"]
    [[steps]]
    kind = "validate"                      # dry-run every input: placement builds, args fit, no compile
    inputs = ["inputs/*.toml"]
    [[steps]]
    kind = "run"                           # real runs; expect = "pass" | "fail"
    inputs = ["inputs/qec13.toml"]
    expect = "pass"
    placement = {device = "lightning.kokkos"}   # optional overrides, like the CLI flags
    isolate = true                         # optional runtime middleware: own process per input,
    timeout_s = 120                        #   kill after N s,
    max_workers = 4                        #   N in parallel
    error_contains = "timeout"             # for expect = "fail": the failure must be this one
    limits = {max_wires = 24}              # classical-resource guard for this step (max_wires, mem_budget_gb, max_call_s)
    [[steps]]
    kind = "artifacts"                     # every run dir from this scenario is complete and consistent
    [[steps]]
    kind = "api"                           # HTTP handlers called in-process (no server)
    routes = ["/health", "/setup"]
    [[steps]]
    kind = "container"                     # scripts/docker.sh <args>; expect = "pass" | "fail"
    args = ["run", "inputs/qec13.toml"]
    [[steps]]
    kind = "shell"                         # any command; expect = "pass" | "fail"
    command = "scripts/e2e.sh rtt"
    dry_run_command = "true"               # what to run under --dry-run (default: skip)

--dry-run turns every step into its cheapest faithful check: `run` validates instead of compiling,
`container run` passes --dry-run into the container, `artifacts` is skipped (nothing was produced),
`doctor`, `validate` and `api` run as normal (they never compile). A dry run of a whole scenario
takes seconds and proves the files, placements, decoders and containers are wired correctly.

Output: results/lifecycle/<stamp>-<name>[-dry]/report.json, log.jsonl, runs/ (run dirs of `run` steps).
"""
from __future__ import annotations

import glob
import json
import os
from contextlib import contextmanager
import shlex
import subprocess
import time
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .obs import get, json_sink

log = get("lifecycle")

ROOT = Path(__file__).resolve().parent.parent
STEP_KINDS = ("doctor", "validate", "run", "artifacts", "api", "container", "shell")


@dataclass
class StepResult:
    index: int
    kind: str
    title: str
    status: str  # pass | fail | skip
    detail: str
    ms: float = 0.0
    items: list[dict[str, Any]] = field(default_factory=list)


def _expand(patterns: list[str]) -> list[Path]:
    out = []
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if not hits:
            raise ValueError(f"no files match {pat!r}")
        out += [Path(h) for h in hits]
    return out


def load_scenario(path: Path) -> dict[str, Any]:
    sc = tomllib.loads(path.read_text())
    sc.setdefault("name", path.stem)
    for i, st in enumerate(sc.get("steps", [])):
        if st.get("kind") not in STEP_KINDS:
            raise ValueError(f"{path}: step {i} has kind {st.get('kind')!r}; known: {STEP_KINDS}")
        if st.get("expect", "pass") not in ("pass", "fail"):
            raise ValueError(f"{path}: step {i} expect must be 'pass' or 'fail'")
    if not sc.get("steps"):
        raise ValueError(f"{path}: no [[steps]]")
    return sc


# --- steps ---------------------------------------------------------------------------------------

def step_doctor(st, ctx):
    from . import doctor

    checks = doctor.run(only=st.get("only"), skip=st.get("skip"))
    failed = [c.name for c in checks if c.status == "fail"]
    warned = [c.name for c in checks if c.status == "warn"]
    items = [asdict(c) for c in checks]
    detail = f"{sum(c.status == 'ok' for c in checks)} ok, {len(warned)} warn, {len(failed)} fail"
    if warned:
        detail += f" (warn: {', '.join(warned)})"
    status = "fail" if failed or (warned and not st.get("allow_warn", True)) else "pass"
    return status, detail + (f"; failed: {', '.join(failed)}" if failed else ""), items


def step_validate(st, ctx):
    from .jobs import load_job, validate_job

    items, bad = [], 0
    for f in _expand(st["inputs"]):
        try:
            notes = validate_job(load_job(f))
            items.append({"input": str(f), "ok": True, "notes": notes})
        except Exception as e:  # noqa: BLE001
            bad += 1
            items.append({"input": str(f), "ok": False, "error": str(e)})
            log.error("validate failed", input=str(f), error=str(e))
    return ("fail" if bad else "pass"), f"{len(items) - bad}/{len(items)} inputs valid (no compile)", items


def step_run(st, ctx):
    from .jobs import load_job, validate_job
    from .runtime import run_jobs

    expect = st.get("expect", "pass")
    files = _expand(st["inputs"])
    overrides = {"placement": st.get("placement", {}), "options": st.get("options", {})}
    jobs = [load_job(f, overrides) for f in files]
    if ctx["dry_run"]:
        items = []
        with _limits_env(st.get("limits", {})):
            notes_by = {str(f): (None if st.get("skip_validate_in_dry_run") else validate_job(j)) for f, j in zip(files, jobs)}
        for f, j in zip(files, jobs):
            if st.get("skip_validate_in_dry_run"):  # e.g. fixtures that crash or hang on purpose
                items.append({"input": str(f), "notes": ["loaded; validation skipped (fixture)"], "would_expect": expect})
                continue
            items.append({"input": str(f), "notes": notes_by[str(f)], "would_expect": expect})
        return "pass", f"validated {len(files)} inputs; at run time each must {expect.upper()}", items
    items, wrong = [], 0
    with _limits_env(st.get("limits", {})):
        results = run_jobs(jobs, ctx["runs_dir"], isolate=st.get("isolate", False), timeout_s=st.get("timeout_s"),
                           max_workers=st.get("max_workers", 1), repeat=st.get("repeat", 1))
    for f, r in zip(files, results):
        if r.get("run_dir"):
            ctx["run_dirs"].append(Path(r["run_dir"]))
        got = "pass" if r["passed"] else "fail"
        ok = got == expect
        wrong += not ok
        items.append({"input": str(f), "run_dir": r.get("run_dir"), "outcome": got, "expected": expect,
                      "first_call_ms": r.get("first_call_ms"), "error": r.get("error"),
                      "native_stderr": r.get("native_stderr", {}).get("known")})
        if st.get("error_contains") and st["error_contains"] not in (r.get("error") or ""):
            wrong += ok  # outcome matched but for the wrong reason
            items[-1]["reason_mismatch"] = f"error should contain {st['error_contains']!r}"
            ok = False
        (log.info if ok else log.error)(f"run outcome {'as expected' if ok else 'UNEXPECTED'}",
                                        input=str(f), outcome=got, expected=expect)
    return ("fail" if wrong else "pass"), f"{len(files) - wrong}/{len(files)} runs ended {expect.upper()} as expected", items


@contextmanager
def _limits_env(limits: dict):
    """A step's `limits = {max_wires = .., mem_budget_gb = .., max_call_s = ..}`, applied for that step only."""
    names = {"max_wires": "PP_MAX_WIRES", "mem_budget_gb": "PP_MEM_BUDGET_GB", "max_call_s": "PP_MAX_CALL_S"}
    saved = {env: os.environ.get(env) for env in names.values()}
    try:
        for k, v in limits.items():
            os.environ[names[k]] = str(v)
        yield
    finally:
        for env, v in saved.items():
            if v is None:
                os.environ.pop(env, None)
            else:
                os.environ[env] = v


def step_artifacts(st, ctx):
    from .jobs import sha256

    if ctx["dry_run"]:
        return "skip", "dry run produced no run directories", []
    if not ctx["run_dirs"]:
        return "fail", "no run directories from earlier steps", []
    items, bad = [], 0
    index = [json.loads(ln) for ln in (ctx["runs_dir"] / "index.jsonl").read_text().splitlines()]
    for d in ctx["run_dirs"]:
        problems = []
        for name in ("circuit.py", "result.json", "log.jsonl"):
            if not (d / name).is_file():
                problems.append(f"missing {name}")
        if not list(d.glob("input.*")):
            problems.append("missing input copy")
        if (d / "result.json").is_file():
            res = json.loads((d / "result.json").read_text())
            if res["circuit_sha256"] != sha256(d / "circuit.py"):
                problems.append("circuit.py copy doesn't match the recorded sha256")
            rows = [r for r in index if r["run_dir"] == str(d)]
            if len(rows) != 1 or rows[0]["passed"] != res["passed"]:
                problems.append("index.jsonl row missing or disagrees with result.json")
            if (d / "log.jsonl").is_file() and not (d / "log.jsonl").read_text().strip():
                problems.append("log.jsonl is empty")
        bad += bool(problems)
        items.append({"run_dir": str(d), "ok": not problems, "problems": problems})
    return ("fail" if bad else "pass"), f"{len(items) - bad}/{len(items)} run directories complete and consistent", items


def step_api(st, ctx):
    try:
        from . import main
    except ImportError as e:
        return ("skip" if st.get("optional", True) else "fail"), f"HTTP layer not installed ({e.name})", []
    handlers = {"/health": lambda: main.health().model_dump(), "/setup": main.setup_info}
    items, bad = [], 0
    for route in st.get("routes", ["/health", "/setup"]):
        if route not in handlers:
            raise ValueError(f"api step: unknown route {route}; known: {sorted(handlers)}")
        body = handlers[route]()
        ok = bool(body) and body.get("backline_available", True) is not False
        bad += not ok
        items.append({"route": route, "ok": ok, "body": body})
    return ("fail" if bad else "pass"), f"{len(items) - bad}/{len(items)} routes answered", items


def _subprocess(cmd: list[str] | str, expect: str, shell: bool = False):
    t = time.perf_counter()
    log.debug("exec", cmd=cmd if isinstance(cmd, str) else shlex.join(cmd))
    p = subprocess.run(cmd, shell=shell, cwd=ROOT, capture_output=True, text=True)
    tail = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip() and "ld: warning" not in ln][-8:]
    got = "pass" if p.returncode == 0 else "fail"
    item = {"cmd": cmd if isinstance(cmd, str) else shlex.join(cmd), "exit": p.returncode, "outcome": got,
            "expected": expect, "s": round(time.perf_counter() - t, 2), "tail": tail}
    return got == expect, item


def step_container(st, ctx):
    args = list(st.get("args", ["info"]))
    expect = st.get("expect", "pass")
    if ctx["dry_run"] and args and args[0] == "run" and "--dry-run" not in args:
        args.append("--dry-run")
        expect = "pass"  # a dry run validates files; an expected failure only shows at run time
    ok, item = _subprocess([str(ROOT / "scripts" / "docker.sh"), *args], expect)
    return ("pass" if ok else "fail"), f"docker.sh {' '.join(args)} -> exit {item['exit']} (expected {expect})", [item]


def step_shell(st, ctx):
    cmd = st.get("dry_run_command") if ctx["dry_run"] else st["command"]
    if ctx["dry_run"] and not cmd:
        return "skip", f"dry run: would run `{st['command']}`", []
    ok, item = _subprocess(cmd, st.get("expect", "pass") if not ctx["dry_run"] else "pass", shell=True)
    return ("pass" if ok else "fail"), f"`{cmd}` -> exit {item['exit']}", [item]


STEPS = {"doctor": step_doctor, "validate": step_validate, "run": step_run, "artifacts": step_artifacts,
         "api": step_api, "container": step_container, "shell": step_shell}


# --- runner --------------------------------------------------------------------------------------

def run_scenario(path: Path, out_root: Path, dry_run: bool = False, fail_fast: bool = False) -> dict[str, Any]:
    # Scenarios are tests: their QUANTUM-REQUIRED reports stay in their own run folders (never overwrite
    # results/QUANTUM-REQUIRED.txt) and skip the measuring ladder, unless the scenario says otherwise.
    os.environ.setdefault("PP_REPORT_LATEST", "0")
    os.environ.setdefault("PP_CALIBRATE", "0")
    sc = load_scenario(path)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = out_root / f"{stamp}-{sc['name']}{'-dry' if dry_run else ''}"
    (out / "runs").mkdir(parents=True)
    ctx = {"dry_run": dry_run, "runs_dir": out / "runs", "run_dirs": []}
    results: list[StepResult] = []
    with json_sink(str(out / "log.jsonl")):
        log.info("scenario start", name=sc["name"], steps=len(sc["steps"]), dry_run=dry_run, out=str(out))
        for i, st in enumerate(sc["steps"], 1):
            title = st.get("title") or st["kind"]
            log.info(f"step {i}/{len(sc['steps'])}: {title}", kind=st["kind"])
            t = time.perf_counter()
            try:
                status, detail, items = STEPS[st["kind"]](st, ctx)
            except Exception as e:  # noqa: BLE001 - a crashing step is a failed step, recorded
                log.error(f"step {i} crashed", error=str(e), exc_info=True)
                status, detail, items = "fail", f"{type(e).__name__}: {e}", []
            r = StepResult(i, st["kind"], title, status, detail, (time.perf_counter() - t) * 1e3, items)
            results.append(r)
            {"pass": log.info, "skip": log.info, "fail": log.error}[status](
                f"step {i}: {status.upper()}", title=title, detail=detail, ms=r.ms)
            if status == "fail" and fail_fast:
                log.warning("stopping: --fail-fast")
                break
        passed = all(r.status != "fail" for r in results) and len(results) == len(sc["steps"])
        log.info(f"scenario {'PASS' if passed else 'FAIL'}", name=sc["name"], dry_run=dry_run,
                 steps=f"{sum(r.status == 'pass' for r in results)} pass, {sum(r.status == 'skip' for r in results)} skip, "
                       f"{sum(r.status == 'fail' for r in results)} fail", out=str(out))
    report = {"scenario": sc["name"], "description": sc.get("description", ""), "file": str(path),
              "dry_run": dry_run, "started": stamp, "passed": passed, "out": str(out),
              "steps": [asdict(r) for r in results]}
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str))
    return report
