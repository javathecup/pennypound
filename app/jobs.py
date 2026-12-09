"""Circuit files + input files -> runs on disk.

A **circuit file** is a Python file that builds a program for a given device, in the style of
upstream demo 2. It defines:

    NAME = "qec13"                         short name
    PLACEMENT = {"backline": True, "decoder": "hgp", "device": "lightning.qubit", "wires": 14}
    def program(dev, **options):           returns a compiled (qjit) callable

An **input file** (TOML or JSON) says what to run it with:

    circuit = "../circuits/qec13.py"       relative to the input file
    name    = "qec13-ixyz"                 label for the run directory
    [placement]                            overrides the circuit's PLACEMENT
    decoder = "hgp"
    [options]                              passed as program(dev, **options)
    decode = true
    [[calls]]                              each call runs program(*args); results are recorded
    label = "X"
    args = [1]
    expect = [1.0, 1.0]                    optional: the run fails if the result differs by more than tol
    tol = 0.02                             optional absolute tolerance (default 1e-6), e.g. for Trotter error

Each run writes a directory under the output root:

    results/runs/20261209-141502-qec13-ixyz/
        input.toml      copy of the input file as given
        circuit.py      copy of the circuit file as run
        result.json     placement, options, versions, host, timings, every call's result and check
        log.jsonl       every log record from the run
    results/runs/index.jsonl   one summary line per run
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import platform
import shutil
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .obs import get, json_sink, span

log = get("jobs")

DEFAULT_PLACEMENT = {"backline": False, "decoder": None, "device": "lightning.qubit", "wires": None, "qec_code": None}


@dataclass
class Job:
    input_path: Path | None  # None when run straight from a circuit file on the command line
    circuit_path: Path
    name: str
    placement: dict[str, Any]
    options: dict[str, Any]
    calls: list[dict[str, Any]]
    raw: dict[str, Any] = field(repr=False)


# --- loading -------------------------------------------------------------------------------------

def load_circuit(path: Path):
    """Import a circuit file as a module and check it defines program(dev, **options)."""
    path = path.resolve()
    spec = importlib.util.spec_from_file_location(f"pp_circuit_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"{path}: not a Python file")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not callable(getattr(mod, "program", None)):
        raise ValueError(f"{path}: circuit files must define program(dev, **options)")
    log.debug("circuit loaded", file=str(path), name=getattr(mod, "NAME", path.stem),
              placement_defaults=json.dumps(getattr(mod, "PLACEMENT", {})))
    return mod


def read_input(path: Path) -> dict[str, Any]:
    text = path.read_bytes()
    if path.suffix == ".json":
        return json.loads(text)
    if path.suffix == ".toml":
        return tomllib.loads(text.decode())
    raise ValueError(f"{path}: input files must be .toml or .json")


def load_job(input_path: Path, overrides: dict[str, Any] | None = None) -> Job:
    """Read an input file, find its circuit, and merge placement: defaults < circuit < input < overrides."""
    input_path = input_path.resolve()
    raw = read_input(input_path)
    if "circuit" not in raw:
        raise ValueError(f"{input_path}: missing `circuit = \"path/to/circuit.py\"`")
    circuit_path = (input_path.parent / raw["circuit"]).resolve()
    if not circuit_path.is_file():
        raise ValueError(f"{input_path}: circuit file not found: {circuit_path}")
    mod = load_circuit(circuit_path)
    overrides = overrides or {}
    placement = {**DEFAULT_PLACEMENT, **getattr(mod, "PLACEMENT", {}), **raw.get("placement", {}),
                 **overrides.get("placement", {})}
    options = {**raw.get("options", {}), **overrides.get("options", {})}
    calls = raw.get("calls") or [{"label": "call", "args": []}]
    for i, c in enumerate(calls):
        c.setdefault("label", f"call{i}")
        c.setdefault("args", [])
    name = overrides.get("name") or raw.get("name") or getattr(mod, "NAME", circuit_path.stem)
    unknown = set(raw) - {"circuit", "name", "placement", "options", "calls"}
    if unknown:
        raise ValueError(f"{input_path}: unknown keys {sorted(unknown)}")
    log.debug("job loaded", input=str(input_path), name=name, calls=len(calls),
              placement=json.dumps(placement), options=json.dumps(options),
              overridden=",".join(sorted({*overrides.get("placement", {}), *overrides.get("options", {})})) or "none")
    explicit = {**raw.get("placement", {}), **overrides.get("placement", {})}
    placement = _sized(mod, placement, options, explicit)
    return Job(input_path, circuit_path, name, _resolve_device(placement), options, calls, raw)


_NO_EXPECT = object()


def job_from_circuit(circuit_path: Path, args: list | None = None, kwargs: dict | None = None,
                     expect: Any = _NO_EXPECT, overrides: dict[str, Any] | None = None, label: str | None = None) -> Job:
    """A one-call job straight from a circuit file: `pennypound circuits/x.py 0.7 --expect 0.0`."""
    circuit_path = circuit_path.resolve()
    if not circuit_path.is_file():
        raise ValueError(f"circuit file not found: {circuit_path}")
    mod = load_circuit(circuit_path)
    overrides = overrides or {}
    placement = {**DEFAULT_PLACEMENT, **getattr(mod, "PLACEMENT", {}), **overrides.get("placement", {})}
    options = dict(overrides.get("options", {}))
    args, kwargs = list(args or []), dict(kwargs or {})
    shown = ", ".join([json.dumps(a) for a in args] + [f"{k}={json.dumps(v)}" for k, v in kwargs.items()])
    call: dict[str, Any] = {"label": label or f"({shown})", "args": args}
    if kwargs:
        call["kwargs"] = kwargs
    if expect is not _NO_EXPECT:
        call["expect"] = expect
    name = overrides.get("name") or getattr(mod, "NAME", circuit_path.stem)
    raw = {"circuit": str(circuit_path), "name": name, "placement": placement, "options": options, "calls": [call]}
    log.debug("job from circuit file", circuit=str(circuit_path), name=name, call=call["label"],
              placement=json.dumps(placement), options=json.dumps(options))
    placement = _sized(mod, placement, options, overrides.get("placement", {}))
    raw["placement"] = placement
    return Job(None, circuit_path, name, _resolve_device(placement), options, [call], raw)


def _sized(mod, placement: dict[str, Any], options: dict[str, Any], explicit: dict[str, Any]) -> dict[str, Any]:
    """Circuits whose size depends on an option define wires(**options); use it unless wires was given."""
    fn = getattr(mod, "wires", None)
    if callable(fn) and "wires" not in explicit:
        import inspect

        accepted = {k: v for k, v in options.items() if k in inspect.signature(fn).parameters}
        placement = {**placement, "wires": int(fn(**accepted))}
    return placement


def _resolve_device(placement: dict[str, Any]) -> dict[str, Any]:
    """Turn device="auto" into the concrete device now, so logs and results say what actually ran."""
    if placement.get("device") != "auto":
        return placement
    from .codes import N
    from .placement import resolve_device

    return {**placement, "device": resolve_device("auto", placement.get("wires") or N + 1), "device_requested": "auto"}


def job_label(job: Job) -> str:
    return job.input_path.name if job.input_path else job.circuit_path.name


# --- running -------------------------------------------------------------------------------------

def build_device(p: dict[str, Any]):
    from . import placement
    from .codes import N
    from .decoders import DECODERS

    wires = p["wires"] or N + 1
    p = {**{k: v for k, v in p.items() if k != "device_requested"}, "device": placement.resolve_device(p["device"], wires)}
    if p["backline"]:
        if p["decoder"] not in DECODERS:
            raise ValueError(f"unknown decoder {p['decoder']!r}; known: {sorted(DECODERS)}")
        return placement.backline(DECODERS[p["decoder"]], p["device"], wires=wires, qec_code=p.get("qec_code"))
    return placement.simulator(p["device"], wires=wires)


def to_jsonable(x: Any) -> Any:
    """jax/numpy arrays and scalars -> plain lists and numbers."""
    if isinstance(x, (list, tuple)):
        return [to_jsonable(v) for v in x]
    if isinstance(x, dict):
        return {k: to_jsonable(v) for k, v in x.items()}
    if hasattr(x, "tolist"):
        return x.tolist()
    return x


def matches(result: Any, expect: Any, tol: float = 1e-6) -> bool:
    if isinstance(expect, (list, tuple)):
        return isinstance(result, list) and len(result) == len(expect) and all(matches(r, e, tol) for r, e in zip(result, expect))
    if isinstance(expect, (int, float)) and isinstance(result, (int, float)):
        return abs(result - expect) <= tol
    return result == expect


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def versions() -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    out = {}
    for p in ("pennylane", "pennylane-catalyst", "pennylane-lightning"):
        try:
            out[p] = version(p)
        except PackageNotFoundError:
            out[p] = "missing"
    return out


class _QuantumRequired(Exception):
    """Raised inside run_job when a classical resource limit (app/limits.py) is reached."""

    def __init__(self, verdict: dict, calls: list):
        super().__init__(verdict["reasons"][0])
        self.verdict, self.calls = verdict, calls


_compiled: dict[str, Any] = {}  # one compiled program per (circuit sha, placement, options) per process


def run_job(job: Job, out_root: Path, repeat: int = 1) -> dict[str, Any]:
    """Compile (or reuse) the program, run every call `repeat` times, write the run directory."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = out_root / f"{stamp}-{job.name}"
    run_dir.mkdir(parents=True, exist_ok=False)
    if job.input_path:
        input_copy = run_dir / f"input{job.input_path.suffix}"
        shutil.copy2(job.input_path, input_copy)
    else:  # run from the command line: record what was asked for as an input file you could rerun
        input_copy = run_dir / "input.json"
        input_copy.write_text(json.dumps({**job.raw, "circuit": str(job.circuit_path)}, indent=2, default=str))
    shutil.copy2(job.circuit_path, run_dir / "circuit.py")

    result: dict[str, Any] = {
        "name": job.name, "run_dir": str(run_dir), "started": stamp,
        "input": str(job.input_path) if job.input_path else "command line", "input_sha256": sha256(input_copy),
        "command": " ".join(__import__("sys").argv),
        "circuit": str(job.circuit_path), "circuit_sha256": sha256(job.circuit_path),
        "placement": job.placement, "options": job.options, "repeat": repeat,
        "versions": versions(), "host": {"system": platform.system(), "machine": platform.machine(),
                                         "python": platform.python_version()},
    }
    with json_sink(str(run_dir / "log.jsonl")):
        key = json.dumps([result["circuit_sha256"], job.placement, job.options], sort_keys=True, default=str)
        from .limits import Limits, in_flight, preflight, write_report  # noqa: F401

        limits = Limits.from_env()
        try:
            guard_mod = load_circuit(job.circuit_path)
            verdict = preflight(job, guard_mod, limits)
            if verdict:
                raise _QuantumRequired(verdict, [])
            with span(log, "build program", circuit=job.circuit_path.name, backline=job.placement["backline"],
                      decoder=job.placement["decoder"], device=job.placement["device"]) as s:
                log.debug("program cache", hit=key in _compiled, entries=len(_compiled))
                if key not in _compiled:
                    mod = load_circuit(job.circuit_path)
                    _compiled[key] = mod.program(build_device(job.placement), **job.options)
                    s["cached"] = False
                else:
                    s["cached"] = True
            program = _compiled[key]
            calls, first_ms = [], None
            from .limits import classical_forecast, history, resources, scaling
            from .monitor import PROGRESS, publish

            watching = PROGRESS.get("active")
            if watching:  # a Monitor is running: publish what each call is and how long it should take
                hist = history(job.circuit_path, guard_mod)
                factor = scaling(hist)[0]
            n_wires = job.placement.get("wires") or 0
            for i, c in enumerate(job.calls):
                times, value = [], None
                res_c = resources(guard_mod, job.options, c["args"]) if watching else None
                if watching:
                    fc = classical_forecast(n_wires, res_c, hist, factor).get("time_per_call_s")
                    publish(name=job.name, label=c["label"], i=i, total=len(job.calls), n=n_wires,
                            gates=(res_c or {}).get("gates"), device=job.placement.get("device"),
                            forecast_s=fc * repeat if fc else None, t_call=time.time())
                for _ in range(repeat):
                    t = time.perf_counter()
                    value = to_jsonable(program(*c["args"], **c.get("kwargs", {})))
                    times.append((time.perf_counter() - t) * 1e3)
                if watching:
                    best = min(times) / 1e3
                    moved = (res_c or {}).get("gates", 0) * 2 * 16 * 2**n_wires  # each gate reads + writes the state
                    publish(last_done={"name": job.name, "label": c["label"], "n": n_wires, "seconds": best,
                                       "first_s": times[0] / 1e3, "gates": (res_c or {}).get("gates"),
                                       "bandwidth": moved / best if moved and best > 0 else None})
                if first_ms is None:
                    first_ms = times[0]  # Catalyst compiles on the first call of a new program (~60 s for qec13)
                ok = matches(value, c["expect"], c.get("tol", 1e-6)) if "expect" in c else None
                calls.append({"label": c["label"], "args": c["args"], "result": value, "expect": c.get("expect"),
                              **({"tol": c.get("tol", 1e-6)} if "expect" in c else {}),
                              "ok": ok, "ms": times, "ms_p50": sorted(times)[len(times) // 2]})
                lvl = log.info if ok is not False else log.error
                lvl(f"call {c['label']}: {'ok' if ok else 'MISMATCH' if ok is False else 'done'}",
                    result=json.dumps(value)[:80], ms=calls[-1]["ms_p50"],
                    **({"first_call": True} if len(calls) == 1 and not s["cached"] else {}))
                compiled_now = len(calls) == 1 and not s["cached"]
                steady = min(times[1:]) if compiled_now and len(times) > 1 else min(times)  # first time includes the compile
                verdict = in_flight(job, guard_mod, c, steady / 1e3, calls, limits,
                                    includes_compile=compiled_now and len(times) == 1)
                if verdict:
                    raise _QuantumRequired(verdict, calls)
            later = sorted([t for c in calls for t in c["ms"]][1:])  # every call after the first (which compiles)
            result.update(build_ms=s.get("ms"), steady_ms_p50=later[len(later) // 2] if later else None)
            result.update(calls=calls, first_call_ms=first_ms,
                          passed=all(c["ok"] is not False for c in calls), error=None)
        except _QuantumRequired as q:  # a classical limit, not a bug: report where it got to and what it'd need
            from .limits import calibrate

            if q.verdict["stage"] == "preflight":
                q.verdict["calibration"] = calibrate(job, guard_mod, limits, q.verdict)
            result["measured_in_run"] = q.verdict.get("calibration", [])
            report = write_report(job, q.verdict, limits, run_dir)
            result.update(calls=q.calls, passed=False, status="quantum-required", quantum_required=str(report),
                          limit=q.verdict["reasons"], error=f"classical limit: {q.verdict['reasons'][0]}",
                          first_call_ms=q.calls[0]["ms"][0] if q.calls else None)
        except Exception as e:  # recorded on disk, re-raised by the caller's choice via `passed`
            log.error("run failed", error=str(e), exc_info=True)
            result.update(calls=[], passed=False, error=f"{type(e).__name__}: {e}")
        result.setdefault("status", "passed" if result.get("passed") else "failed")

    (run_dir / "result.json").write_text(json.dumps(result, indent=2, default=str))
    summary = {k: result.get(k) for k in ("name", "started", "run_dir", "passed", "status", "error", "first_call_ms")}
    summary["host"] = f"{result['host']['system']}/{result['host']['machine']}"
    summary["checks"] = f"{sum(c['ok'] is True for c in result['calls'])}/{sum(c['ok'] is not None for c in result['calls'])}"
    with open(out_root / "index.jsonl", "a") as f:
        f.write(json.dumps(summary) + "\n")
    label = "QUANTUM-REQUIRED" if result["status"] == "quantum-required" else "PASS" if result["passed"] else "FAIL"
    log.info(f"run {label}", name=job.name, run_dir=str(run_dir), checks=summary["checks"])
    return result


# --- dry run -------------------------------------------------------------------------------------

def validate_job(job: Job) -> list[str]:
    """Everything a run does except compiling and executing. Raises ValueError on the first problem.

    1. the circuit's program() accepts the input's [options]
    2. the placement builds (decoder library found, Backline constructed, or plain simulator)
    3. program(dev, **options) returns a compilable object (qjit is lazy: nothing compiles here)
    4. every [[calls]] entry's args fit the compiled function's signature
    """
    import inspect

    notes = []
    mod = load_circuit(job.circuit_path)
    try:
        inspect.signature(mod.program).bind(None, **job.options)
    except TypeError as e:
        raise ValueError(f"{job_label(job)}: [options] don't fit program(dev, ...): {e}") from e
    notes.append(f"options fit program{inspect.signature(mod.program)}")

    from .limits import Limits, classical_forecast, history, human_time, preflight, scaling

    limits = Limits.from_env()
    verdict = preflight(job, mod, limits)
    if verdict:  # don't build a simulator the guard would refuse; say what a real run would do
        notes.append("classical limit: " + "; ".join(verdict["reasons"])
                     + " -> a real run stops here and writes QUANTUM-REQUIRED.txt (exit 3)")
        log.debug("dry run: quantum required", name=job.name, reason=verdict["reasons"][0])
        return notes
    hist = history(job.circuit_path, mod)
    from .limits import resources as _res
    res = _res(mod, job.options, job.calls[0]["args"]) if job.calls else None
    fc = classical_forecast(job.placement.get("wires") or 0, res, hist, scaling(hist)[0])
    notes.append(f"within classical limits: memory {fc['state_memory']}"
                 + (f", ~{human_time(fc['time_per_call_s'])} per call (forecast)" if "time_per_call_s" in fc else ""))

    dev = build_device(job.placement)
    notes.append(f"placement builds: {type(dev).__name__}"
                 + (f" with decoder {job.placement['decoder']}" if job.placement["backline"] else ""))

    if (getattr(mod, "COMPILES_ON_BUILD", False) or job.placement.get("qec_code")
            or all(not c["args"] and not c.get("kwargs") for c in job.calls)):
        # Catalyst compiles AOT (type-hinted), no-argument and qec_code programs as soon as they're built.
        notes.append("program build skipped: this program compiles on construction (AOT / no arguments / qec_code)")
        log.debug("dry run ok", name=job.name, notes=" | ".join(notes))
        return notes

    prog = mod.program(dev, **job.options)
    inner = getattr(prog, "original_function", None) or getattr(prog, "user_function", None) or prog
    sig = inspect.signature(inner)
    for c in job.calls:
        try:
            sig.bind(*c["args"], **c.get("kwargs", {}))
        except TypeError as e:
            raise ValueError(f"{job_label(job)}: call {c['label']!r} args {c['args']} don't fit {sig}: {e}") from e
    notes.append(f"{len(job.calls)} calls fit {getattr(inner, '__name__', 'program')}{sig}; "
                 f"{sum('expect' in c for c in job.calls)} have expectations")
    log.debug("dry run ok", name=job.name, notes=" | ".join(notes))
    return notes
