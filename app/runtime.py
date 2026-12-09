"""Middleware for Catalyst processes: how compiles and runs are executed, isolated and observed.

Catalyst compiles Python into native code (MLIR -> LLVM -> a shared library it links with the
system toolchain) and runs it inside the calling process. That has four consequences this layer
handles:

    crashes      a native fault (bad decoder, runtime bug) kills the whole process
                 -> isolate=True runs each job in its own spawned process; a crash becomes a
                    failed run with the signal name, and everything else keeps going
    hangs        a stuck compile or a Backline round that never returns blocks forever
                 -> timeout_s kills the job's process and records a timeout
    CPU load     each compile saturates a core for ~1-60 s
                 -> max_workers bounds how many jobs compile/run at once (isolated jobs only;
                    in one process Catalyst programs run one after another)
    native noise the linker and C libraries write straight to fd 2 ("ld: warning ... built for
                 newer macOS"), bypassing Python logging
                 -> native stderr is captured per run into native_stderr.log, classified
                    (known-harmless linker warnings vs anything else) and summarised in
                    result.json and the log; unknown lines are logged as warnings

    run_jobs(jobs, out_root, isolate=False, timeout_s=None, max_workers=1, repeat=1) -> [result]

In-process mode (the default) keeps compiled programs cached across jobs in the same process,
which is fastest when several inputs share a circuit and placement. Isolated mode pays process
start-up (~1 s) and recompiles per job, in exchange for crash and hang containment.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import re
import signal
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .obs import get

log = get("runtime")

HARMLESS = [
    (re.compile(r"^ld: warning: .*built for newer '?macOS'? version"), "linker: object built for a newer macOS (harmless)"),
    (re.compile(r"^ld: warning: "), "linker warning"),
]


# --- native stderr capture -----------------------------------------------------------------------

@contextmanager
def native_stderr(path: Path):
    """Redirect fd 2 (C/C++/linker output, not Python logging) into `path` while the block runs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = os.dup(2)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    os.dup2(fd, 2)
    os.close(fd)
    try:
        yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)


def classify(path: Path) -> dict[str, Any]:
    lines = [ln for ln in path.read_text(errors="replace").splitlines() if ln.strip()] if path.is_file() else []
    known: dict[str, int] = {}
    other = []
    for ln in lines:
        for rx, label in HARMLESS:
            if rx.search(ln):
                known[label] = known.get(label, 0) + 1
                break
        else:
            other.append(ln)
    return {"lines": len(lines), "known": known, "other": len(other), "other_tail": other[-10:]}


def _attach_native(result: dict[str, Any], stderr_file: Path) -> None:
    """Move the captured file into the run directory and record its summary in result.json."""
    summary = classify(stderr_file)
    run_dir = Path(result.get("run_dir", ""))
    if run_dir.is_dir() and stderr_file.is_file():
        stderr_file.replace(run_dir / "native_stderr.log")
        summary["file"] = str(run_dir / "native_stderr.log")
        res_file = run_dir / "result.json"
        if res_file.is_file():
            on_disk = json.loads(res_file.read_text())
            on_disk["native_stderr"] = summary
            res_file.write_text(json.dumps(on_disk, indent=2, default=str))
    result["native_stderr"] = summary
    known = ", ".join(f"{n}x {k}" for k, n in summary["known"].items()) or "none"
    if summary["other"]:
        log.warning("native stderr: unrecognised output", name=result.get("name"), lines=summary["other"],
                    known=known, last=summary["other_tail"][-1][:120])
    else:
        log.debug("native stderr", name=result.get("name"), lines=summary["lines"], known=known)


# --- one job -------------------------------------------------------------------------------------

def _run_here(job, out_root: Path, repeat: int) -> dict[str, Any]:
    from .jobs import run_job

    with tempfile.NamedTemporaryFile(dir=out_root, prefix=".native-", suffix=".log", delete=False) as tmp:
        stderr_file = Path(tmp.name)
    try:
        with native_stderr(stderr_file):
            result = run_job(job, out_root, repeat=repeat)
        _attach_native(result, stderr_file)
        return result
    finally:
        stderr_file.unlink(missing_ok=True)


def _child(job, out_root: str, repeat: int, log_env: dict[str, str], q) -> None:
    os.environ.update({k: v for k, v in log_env.items() if v})
    from .obs import setup

    setup()
    try:
        q.put(_run_here(job, Path(out_root), repeat))
    except BaseException as e:  # noqa: BLE001 - report anything to the parent
        q.put({"name": job.name, "passed": False, "error": f"{type(e).__name__}: {e}", "calls": []})


def _signal_name(code: int) -> str:
    try:
        return signal.Signals(-code).name
    except ValueError:
        return f"signal {-code}"


def _run_isolated(job, out_root: Path, repeat: int, timeout_s: float | None) -> dict[str, Any]:
    ctx = mp.get_context("spawn")  # fresh interpreter: no inherited Catalyst/JAX state
    q = ctx.Queue()
    log_env = {k: os.environ.get(k, "") for k in ("PP_LOG_LEVEL", "PP_DEBUG", "PP_CATALYST_VERBOSE",
                                                  "PP_CATALYST_LOG", "PP_KEEP_IR", "PP_RUN_ID", "NO_COLOR")}
    p = ctx.Process(target=_child, args=(job, str(out_root), repeat, log_env, q), name=f"pp-{job.name}")
    t = time.perf_counter()
    p.start()
    log.info("isolated job started", name=job.name, pid=p.pid, timeout_s=timeout_s or "none")
    p.join(timeout_s)
    wall = time.perf_counter() - t
    if p.is_alive():
        p.kill()
        p.join()
        log.error("isolated job timed out: killed", name=job.name, pid=p.pid, timeout_s=timeout_s)
        result = {"name": job.name, "passed": False, "error": f"timeout after {timeout_s} s (process killed)", "calls": []}
    elif not q.empty():
        result = q.get()
    else:
        why = _signal_name(p.exitcode) if p.exitcode and p.exitcode < 0 else f"exit code {p.exitcode}"
        log.error("isolated job crashed", name=job.name, pid=p.pid, reason=why)
        result = {"name": job.name, "passed": False, "error": f"process crashed ({why}) before reporting", "calls": []}
    result.update(isolated=True, pid=p.pid, wall_s=round(wall, 2))
    if "run_dir" not in result:  # killed or crashed before run_job wrote anything: still leave a record
        with open(out_root / "index.jsonl", "a") as f:
            f.write(json.dumps({"name": job.name, "started": time.strftime("%Y%m%d-%H%M%S"), "run_dir": None,
                                "passed": False, "error": result["error"], "checks": "0/0", "host": "isolated"}) + "\n")
    return result


# --- many jobs -----------------------------------------------------------------------------------

def run_jobs(jobs: list, out_root: Path, isolate: bool = False, timeout_s: float | None = None,
             max_workers: int = 1, repeat: int = 1) -> list[dict[str, Any]]:
    out_root.mkdir(parents=True, exist_ok=True)
    if (timeout_s or max_workers > 1) and not isolate:
        log.info("timeout/parallel runs need process isolation: enabling it")
        isolate = True
    log.info("runtime", jobs=len(jobs), mode="isolated" if isolate else "in-process",
             max_workers=max_workers if isolate else 1, timeout_s=timeout_s or "none")
    if not isolate:
        return [_run_here(j, out_root, repeat) for j in jobs]
    if max_workers <= 1:
        return [_run_isolated(j, out_root, repeat, timeout_s) for j in jobs]
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="pp-job") as pool:
        return list(pool.map(lambda j: _run_isolated(j, out_root, repeat, timeout_s), jobs))


def default_workers() -> int:
    """Performance cores on Apple Silicon (compiles are single-threaded and CPU-bound), else half the CPUs."""
    try:
        import subprocess

        n = int(subprocess.run(["sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True).stdout)
        return max(1, n)
    except (ValueError, OSError):
        return max(1, (os.cpu_count() or 2) // 2)
