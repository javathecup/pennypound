"""pennypound: compile and run PennyLane/Catalyst circuit files, with live logs.

Run a circuit file with arguments (logs stream to the terminal, a summary prints at the end):

    pennypound circuits/quickstart/basic.py 0.7
    pennypound circuits/quickstart/basic.py 0.7 --expect 0.0          check the result
    pennypound circuits/quickstart/control_flow.py 0.3 5 true -d lightning.qubit
    pennypound circuits/quickstart/gradients.py 0.4 -o diff_method=parameter-shift
    pennypound circuits/qec13.py 1 -v                                  every component at DEBUG
    pennypound circuits/qec13.py 1 --dry-run                           validate only, no compile
    python circuits/quickstart/basic.py 0.7                            same thing, from the file itself

Arguments after the file are passed to the compiled circuit, parsed as JSON where possible
(0.7 -> float, 5 -> int, true -> bool, [1,2] -> list, anything else -> string).

Run input files (several calls with expectations, see inputs/):

    pennypound inputs/qec13.toml
    pennypound inputs/quickstart/*.toml -j 4 --timeout 300            parallel isolated processes

Look at what happened:

    pennypound runs                    recent runs
    pennypound show                    last run: results, checks, timings (or: show qs-basic / show <dir>)
    pennypound logs                    last run's log (or: logs qs-basic --level DEBUG --component placement)

Everything else:

    pennypound findmax --threshold-s 30   climb one spin at a time: the most this computer can do in 30 s per call
    pennypound tui                     interactive: pick a circuit, set args/device, run, watch logs, browse runs
    pennypound new NAME                scaffold circuits/NAME.py (runnable straight away)
    pennypound list                    circuit and input files
    pennypound doctor                  component checks, no compile (seconds)
    pennypound lifecycle scenarios/full.toml [--dry-run]
    pennypound info | serve

Classical limits: --max-wires N, --mem-budget-gb GB, --max-call-s S (or PP_* env). Past them the run
stops (exit 3) and writes QUANTUM-REQUIRED.txt: telemetry, classical and quantum-hardware forecasts.

Logs: INFO by default on stderr. -v = DEBUG for every component, --debug decoders,placement = only
those, -q = warnings and errors only. PP_CATALYST_VERBOSE=1 shows Catalyst's compile stages.
Results go to <repo>/results/runs/ wherever you run from. Exit 0 = all checks passed.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

from . import __version__
from .obs import COMPONENTS, get, setup

log = get("cli")

ROOT = Path(__file__).resolve().parent.parent  # the pennypound checkout (or /opt/pennypound in the container)
RUNS = ROOT / "results" / "runs"
SUBCOMMANDS = ("run", "show", "logs", "runs", "new", "list", "info", "doctor", "lifecycle", "capacity", "machine", "findmax", "tui", "serve")


# --- small helpers -------------------------------------------------------------------------------

def _value(text: str):
    """'0.7' -> 0.7, '5' -> 5, 'true' -> True, '[1,2]' -> [1, 2], 'abc' -> 'abc'."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _kv(pairs: list[str]) -> dict:
    out = {}
    for p in pairs:
        if "=" not in p:
            raise SystemExit(f"error: expected key=value, got {p!r}")
        k, v = p.split("=", 1)
        out[k] = _value(v)
    return out


def _short(path: str | Path | None) -> str:
    if not path:
        return "-"
    p = Path(path)
    for base in (Path.cwd(), ROOT):
        try:
            return str(p.resolve().relative_to(base.resolve()))
        except ValueError:
            continue
    return str(p)


def _fmt(v, width: int = 70) -> str:
    s = json.dumps(v, default=str)
    return s if len(s) <= width else s[: width - 3] + "..."


def _ms(v) -> str:
    if v is None:
        return "-"
    return f"{v / 1e3:.2f} s" if v >= 1000 else f"{v:.2f} ms" if v >= 1 else f"{v * 1e3:.0f} us"


# --- run -----------------------------------------------------------------------------------------

def _summary(r: dict) -> str:
    """Human-readable result block for one run."""
    calls = r.get("calls", [])
    checked = [c for c in calls if c.get("ok") is not None]
    status = "QUANTUM-REQUIRED" if r.get("status") == "quantum-required" else "PASS" if r.get("passed") else "FAIL"
    head = f"{status}  {r.get('name')}"
    if checked:
        head += f"  {sum(c['ok'] for c in checked)}/{len(checked)} checks"
    pl = r.get("placement") or {}
    if pl:
        dev = pl.get("device")
        head += f"  device={dev}" + (f" backline decoder={pl.get('decoder')}" if pl.get("backline") else "")
    lines = [head]
    if r.get("error"):
        lines.append(f"  error: {r['error']}")
    for c in calls:
        mark = {True: "ok ", False: "BAD", None: "   "}[c.get("ok")]
        line = f"  {mark} {c['label']:<28} -> {_fmt(c['result'])}"
        if c.get("ok") is False:
            line += f"   expected {_fmt(c['expect'], 40)}"
        lines.append(line)
    if calls:
        t = f"  time: build {_ms(r.get('build_ms'))}, first call {_ms(r.get('first_call_ms'))} (includes compile)"
        if r.get("steady_ms_p50") is not None:
            t += f", then {_ms(r['steady_ms_p50'])} per call"
        lines.append(t)
    ns = r.get("native_stderr") or {}
    if ns.get("other"):
        lines.append(f"  native stderr: {ns['other']} unrecognised line(s), e.g. {ns['other_tail'][-1][:80]!r}")
    if r.get("run_dir"):
        lines.append(f"  run dir: {_short(r['run_dir'])}   (pennypound logs {r.get('name')})")
    return "\n".join(lines)


def _placement_overrides(a) -> dict:
    placement = _kv(a.placement)
    if a.backline is not None:
        placement["backline"] = a.backline
    for k in ("decoder", "device", "wires"):
        if getattr(a, k) is not None:
            placement[k] = getattr(a, k)
    return placement


def cmd_run(a: argparse.Namespace) -> int:
    from .jobs import job_from_circuit, load_job, validate_job

    for flag, env in (("max_wires", "PP_MAX_WIRES"), ("mem_budget_gb", "PP_MEM_BUDGET_GB"), ("max_call_s", "PP_MAX_CALL_S")):
        if getattr(a, flag) is not None:  # via the environment so isolated child processes apply the same limits
            os.environ[env] = str(getattr(a, flag))
    overrides = {"placement": _placement_overrides(a), "options": _kv(a.option)}
    if a.name:
        overrides["name"] = a.name
    first = Path(a.targets[0])
    try:
        if first.suffix == ".py":  # circuit file + call arguments
            kwargs = _kv(a.kw)
            expect = {} if a.expect is None else {"expect": _value(a.expect)}
            jobs = [job_from_circuit(first, [_value(x) for x in a.targets[1:]], kwargs, overrides=overrides, **expect)]
            if a.tol is not None:
                jobs[0].calls[0]["tol"] = a.tol
        else:  # input files (globs expanded here too, for shells that don't)
            files = [Path(m) for t in a.targets for m in (sorted(glob.glob(t)) or [t])]
            bad = [f for f in files if f.suffix not in (".toml", ".json")]
            if bad:
                raise ValueError(f"expected input files (.toml/.json) after an input file, got {[str(b) for b in bad]}")
            if a.expect is not None or a.kw:
                raise ValueError("--expect/--kw apply to a circuit file (.py); input files carry their own calls")
            jobs = [load_job(f, overrides) for f in files]
    except (ValueError, OSError) as e:
        log.error(str(e))
        return 2

    for j in jobs:
        log.info("plan", name=j.name, circuit=_short(j.circuit_path), calls=len(j.calls),
                 device=j.placement["device"], backline=j.placement["backline"],
                 **({"decoder": j.placement["decoder"]} if j.placement["backline"] else {}),
                 **({"options": json.dumps(j.options)} if j.options else {}))

    if a.dry_run:
        bad = 0
        for j in jobs:
            try:
                notes = validate_job(j)
                print(f"VALID  {j.name}")
                for n in notes:
                    print(f"  - {n}")
            except Exception as e:  # noqa: BLE001
                bad += 1
                print(f"INVALID  {j.name}: {e}")
        return 1 if bad else 0

    from .runtime import run_jobs

    from . import ui

    what = jobs[0].name if len(jobs) == 1 else f"{len(jobs)} runs"
    isolated = a.isolate or a.timeout or a.jobs > 1  # children print their own logs; a parent spinner would tangle with them
    from .monitor import Monitor

    watch = a.monitor if a.monitor is not None else True
    mon = None
    if watch:
        label = f"{what} · {jobs[0].placement.get('wires')} qubits" + (f" · {a.jobs} parallel workers" if a.jobs > 1 else "")
        tele = Path(a.out) / f"telemetry-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
        mon = Monitor(label=label, interval=a.sample_s, path=tele)
        ctx = mon
    else:
        ctx = ui.status(f"compiling and running {what} (Catalyst compiles on the first call)") if not isolated else ui.nullcontext()
    with ctx:
        results = run_jobs(jobs, Path(a.out), isolate=a.isolate, timeout_s=a.timeout, max_workers=a.jobs, repeat=a.repeat)
    if mon is not None:
        summ = mon.summary()
        for r in results:  # keep what the hardware did with each run
            r["telemetry"] = {**{k: v for k, v in summ.items() if k != "calls"}, "file": str(mon.path)}
            rf = Path(r.get("run_dir") or "") / "result.json"
            if rf.is_file():
                on_disk = json.loads(rf.read_text())
                on_disk["telemetry"] = r["telemetry"]
                rf.write_text(json.dumps(on_disk, indent=2, default=str))
        _print_hardware_summary(summ, mon, to_stderr=a.json)
    if a.json:
        for r in results:
            print(json.dumps({"name": r["name"], "passed": r["passed"], "status": r.get("status"),
                              "quantum_required": r.get("quantum_required"), "run_dir": r.get("run_dir"), "error": r.get("error"),
                              "results": {c["label"]: c["result"] for c in r.get("calls", [])}}, default=str))
    elif ui.enabled():
        ui.print_runs_results(results, _short)
    else:
        print()
        print("\n\n".join(_summary(r) for r in results))
    quantum = [r for r in results if r.get("status") == "quantum-required"]
    if quantum and not a.json:
        _quantum_alert(quantum, ui)
    if quantum:
        return 3
    return 0 if all(r["passed"] for r in results) else 1


def _print_hardware_summary(summ: dict, mon, to_stderr: bool = False) -> None:
    """What this computer did during the run, in one block."""
    from .limits import human_bytes, human_time

    if not summ:
        return
    p = mon.prof
    bw = summ.get("best_call_bandwidth_gbs")
    lines = [f"duration {human_time(summ['duration_s'])} · peak {summ['peak_cores_busy']:.1f} of {p.get('logical_cpus')} cores busy "
             f"(avg {summ['avg_cores_busy']:.1f}) · {summ['peak_workers']} process(es)",
             f"memory: this run peaked at {human_bytes(summ['peak_run_rss_bytes'])}; system peaked at "
             f"{human_bytes(summ['peak_system_mem_bytes'])} of {human_bytes(p.get('memory_bytes') or 0)}"]
    if bw:
        lines.append(f"bandwidth: best call moved {bw:.0f} GB/s = {bw / (summ['measured_peak_bandwidth_gbs'] or bw) * 100:.0f}% of the "
                     f"measured {summ['measured_peak_bandwidth_gbs']} GB/s (each gate streams the whole state through memory)")
    for c in summ.get("calls", [])[-6:]:
        if c.get("bandwidth"):
            lines.append(f"  {c['name']} {c['label']}: {human_time(c['seconds'])}, {c['bandwidth'] / 1e9:.0f} GB/s at {c['n']} qubits")
    lines.append(f"samples: {summ['samples']} in {_short(mon.path)}")
    from . import ui

    if ui.enabled() and not to_stderr:
        from rich.panel import Panel
        from rich.text import Text

        ui.out_console().print(Panel(Text("\n".join(lines)), title="what this computer did", title_align="left", border_style="cyan"))
    else:  # with --json, stdout stays machine-readable
        print("\nwhat this computer did:\n  " + "\n  ".join(lines), file=sys.stderr if to_stderr else sys.stdout)


def _quantum_alert(results: list[dict], ui) -> None:
    """Show the headline of each QUANTUM-REQUIRED report: why it stopped and what it would take."""
    for r in results:
        path = Path(r["quantum_required"])
        text = path.read_text() if path.is_file() else ""
        keep = [ln for ln in text.splitlines()
                if ln.startswith(("STOPPED", "  - ", "   largest completed", "   memory needed", "   time per call",
                                  "   logical qubits", "   noisy hardware", "   error-corrected"))]
        body = "\n".join(keep) + f"\n\nfull report: {_short(path)}  (latest copy: results/QUANTUM-REQUIRED.txt)"
        if ui.enabled():
            from rich.panel import Panel
            from rich.text import Text

            ui.out_console().print(Panel(Text(body), title=Text("QUANTUM REQUIRED", style="bold black on yellow"),
                                         title_align="left", border_style="yellow"))
        else:
            print("\n" + "!" * 78 + "\nQUANTUM REQUIRED\n" + body + "\n" + "!" * 78)


# --- looking at runs -----------------------------------------------------------------------------

def _index(out: Path) -> list[dict]:
    f = out / "index.jsonl"
    return [json.loads(ln) for ln in f.read_text().splitlines() if ln.strip()] if f.is_file() else []


def _find_run(ref: str, out: Path) -> Path:
    """'last', a run name (latest match), an index from the end (-2), or a directory."""
    p = Path(ref)
    if p.is_dir() and (p / "result.json").is_file():
        return p
    rows = [r for r in _index(out) if r.get("run_dir")]
    if not rows:
        raise ValueError(f"no runs recorded in {out}")
    if ref == "last":
        return Path(rows[-1]["run_dir"])
    if ref.lstrip("-").isdigit():
        return Path(rows[int(ref)]["run_dir"])
    hits = [r for r in rows if ref in r["name"] or ref in r["run_dir"]]
    if not hits:
        raise ValueError(f"no run matches {ref!r} (see `pennypound runs`)")
    return Path(hits[-1]["run_dir"])


def _resolve_run_dir(d: Path) -> Path:
    return d if d.is_absolute() else (ROOT / d if (ROOT / d).is_dir() else d)


def cmd_show(a: argparse.Namespace) -> int:
    try:
        d = _resolve_run_dir(_find_run(a.run, Path(a.out)))
    except ValueError as e:
        log.error(str(e))
        return 2
    r = json.loads((d / "result.json").read_text())
    from . import ui

    if ui.enabled():
        ui.print_show(r, sorted(p.name for p in d.iterdir()), _short)
        return 0 if r.get("passed") else 1
    print(_summary(r))
    print(f"  input: {r.get('input')}   circuit: {_short(r.get('circuit'))}")
    if r.get("command"):
        print(f"  command: {r['command']}")
    print(f"  versions: {', '.join(f'{k} {v}' for k, v in r.get('versions', {}).items())}   host: {r.get('host', {}).get('system')}/{r.get('host', {}).get('machine')}")
    ns = r.get("native_stderr") or {}
    if ns:
        known = ", ".join(f"{n}x {k}" for k, n in ns.get("known", {}).items()) or "none"
        print(f"  native stderr: {ns.get('lines', 0)} line(s); known: {known}; other: {ns.get('other', 0)}")
    print(f"  files: {', '.join(sorted(p.name for p in d.iterdir()))}")
    return 0 if r.get("passed") else 1


_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}


def cmd_logs(a: argparse.Namespace) -> int:
    from .obs import _fmt_val

    try:
        d = _resolve_run_dir(_find_run(a.run, Path(a.out)))
    except ValueError as e:
        log.error(str(e))
        return 2
    floor = _LEVELS[a.level.upper()]
    comps = set(a.component.split(",")) if a.component else None
    shown = 0
    for ln in (d / "log.jsonl").read_text().splitlines():
        rec = json.loads(ln)
        if _LEVELS.get(rec["level"], 20) < floor or (comps and rec["component"] not in comps):
            continue
        if a.grep and a.grep not in ln:
            continue
        ts = time.strftime("%H:%M:%S", time.localtime(rec["ts"])) + f".{int(rec['ts'] % 1 * 1000):03d}"
        extra = {k: v for k, v in rec.items() if k not in ("ts", "level", "component", "msg", "run_id", "exc")}
        tail = "  " + " ".join(f"{k}={_fmt_val(v)}" for k, v in extra.items()) if extra else ""
        print(f"{ts} {rec['level']:<5} {rec['component']:<10} {rec['msg']:<44}{tail}")
        if rec.get("exc") and floor <= 40:
            print(rec["exc"])
        shown += 1
    native = d / "native_stderr.log"
    if a.native and native.is_file():
        print(f"\n--- native stderr ({_short(native)}) ---")
        print(native.read_text().rstrip() or "(empty)")
    print(f"\n{shown} record(s) from {_short(d / 'log.jsonl')}", file=sys.stderr)
    return 0


def cmd_runs(a: argparse.Namespace) -> int:
    rows = _index(Path(a.out))
    if not rows:
        print(f"no runs yet in {_short(a.out)}")
        return 0
    from . import ui

    if ui.enabled():
        ui.print_runs(rows[-a.last:], _short)
        return 0
    for r in rows[-a.last:]:
        status = "PASS" if r["passed"] else "FAIL"
        print(f"{r['started']}  {status}  {r['checks']:<5} {r.get('host', '?'):<14} {r['name']:<26} {_short(r['run_dir'])}"
              + (f"  error={r['error']}" if r.get("error") else ""))
    return 0


# --- files ---------------------------------------------------------------------------------------

def cmd_list(a: argparse.Namespace) -> int:
    from .jobs import load_circuit, read_input

    for p in sorted(Path(a.circuits).rglob("*.py")):
        try:
            mod = load_circuit(p)
            print(f"circuit  {_short(p):<44} {(mod.__doc__ or getattr(mod, 'NAME', p.stem)).strip().splitlines()[0][:90]}")
        except Exception as e:  # noqa: BLE001 - list everything, flag broken files
            print(f"circuit  {_short(p):<44} BROKEN: {e}")
    for p in sorted([*Path(a.inputs).rglob("*.toml"), *Path(a.inputs).rglob("*.json")]):
        try:
            raw = read_input(p)
            print(f"input    {_short(p):<44} -> {raw.get('circuit')}  ({len(raw.get('calls', []))} calls)")
        except Exception as e:  # noqa: BLE001
            print(f"input    {_short(p):<44} BROKEN: {e}")
    return 0


_CIRCUIT_TEMPLATE = '''"""{name}: describe what this circuit does in one line.

Run it:   pennypound {path} 0.5          (or: python {path} 0.5)
          pennypound {path} 0.5 --expect 0.8775825618903728 -v

program(dev, **options) gets a device (device="auto" picks the measured best simulator for this
machine) and returns the compiled circuit; arguments on the command line go to circuit(...).
"""
import pennylane as qp
from catalyst import qjit

NAME = "{name}"
PLACEMENT = {{"device": "auto", "wires": 2}}


def program(dev, shots=None):
    @qjit
    @qp.set_shots(shots)
    @qp.qnode(dev)
    def circuit(theta):
        qp.RX(theta, wires=0)
        qp.CNOT(wires=[0, 1])
        return qp.expval(qp.PauliZ(1))

    return circuit


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
'''


def cmd_new(a: argparse.Namespace) -> int:
    c = Path(a.circuits) / f"{a.name}.py"
    if c.exists():
        log.error(f"{_short(c)} already exists")
        return 2
    c.parent.mkdir(parents=True, exist_ok=True)
    c.write_text(_CIRCUIT_TEMPLATE.format(name=a.name, path=_short(c)))
    print(f"created {_short(c)}\nrun it:  pennypound {_short(c)} 0.5")
    return 0


# --- system --------------------------------------------------------------------------------------

def cmd_info(a: argparse.Namespace) -> int:
    from . import STACK
    from .decoders import DECODER_DIR, DECODERS
    from .jobs import versions

    try:
        from .programs import backline_status
        ok, detail = backline_status()
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"{type(e).__name__}: {e}"
    print(json.dumps({
        "pennypound": __version__, "root": str(ROOT), "installed": versions(), "expected": STACK,
        "backline_available": ok, "backline_detail": detail, "decoder_dir": str(DECODER_DIR),
        "decoders": {d.name: {"lib": str(d.lib), "available": d.available(), "code": d.code} for d in DECODERS.values()},
    }, indent=2))
    return 0 if ok else 1


def cmd_doctor(a: argparse.Namespace) -> int:
    from . import doctor

    if a.components:
        for name, what in COMPONENTS.items():
            print(f"{name:<10} {what}")
        return 0
    checks = doctor.run(only=a.only.split(",") if a.only else None, skip=a.skip)
    from . import ui

    if a.json:
        print(json.dumps([c.__dict__ for c in checks], indent=2))
    elif ui.enabled():
        ui.print_doctor(checks)
    else:
        mark = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL", "skip": "skip"}
        print()
        for c in checks:
            print(f"  {mark[c.status]}  {c.name:<10} {c.detail}")
        print(f"\n  {sum(c.status == 'ok' for c in checks)} ok, {sum(c.status == 'warn' for c in checks)} warn, "
              f"{sum(c.status == 'fail' for c in checks)} fail, {sum(c.status == 'skip' for c in checks)} skip")
    return 1 if any(c.status == "fail" for c in checks) else 0


def cmd_lifecycle(a: argparse.Namespace) -> int:
    from .lifecycle import load_scenario, run_scenario

    os.chdir(ROOT)  # scenarios name files relative to the repo
    if a.list:
        for p in sorted(Path("scenarios").glob("*.toml")):
            sc = load_scenario(p)
            print(f"{p}  {len(sc['steps'])} steps  {sc.get('description', '').split(chr(10))[0]}")
        return 0
    if not a.scenarios:
        log.error("give scenario files, or --list")
        return 2
    reports = []
    for path in a.scenarios:
        try:
            reports.append(run_scenario(Path(path), Path(a.out), dry_run=a.dry_run, fail_fast=a.fail_fast))
        except (ValueError, OSError) as e:
            log.error(str(e))
            return 2
    from . import ui

    if ui.enabled():
        ui.print_lifecycle(reports, _short)
        return 0 if all(r["passed"] for r in reports) else 1
    print()
    for r in reports:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['scenario']}{' (dry run)' if r['dry_run'] else ''}  -> {_short(r['out'])}/report.json")
        for st in r["steps"]:
            print(f"   {st['status'].upper():<4}  {st['index']:>2}. {st['title']:<44} {st['detail']}  ({st['ms'] / 1e3:.1f}s)")
    return 0 if all(r["passed"] for r in reports) else 1


def cmd_capacity(a: argparse.Namespace) -> int:
    """Would this run fit on this computer? Memory, forecast time and the guard's verdict, without running."""
    from .jobs import job_from_circuit, load_circuit, load_job
    from .limits import Limits, estimate, human_bytes, human_time

    for flag, env in (("max_wires", "PP_MAX_WIRES"), ("mem_budget_gb", "PP_MEM_BUDGET_GB"), ("max_call_s", "PP_MAX_CALL_S")):
        if getattr(a, flag) is not None:
            os.environ[env] = str(getattr(a, flag))
    overrides = {"placement": {"device": a.device} if a.device else {}, "options": _kv(a.option)}
    first = Path(a.targets[0])
    try:
        job = (job_from_circuit(first, [_value(x) for x in a.targets[1:]], overrides=overrides) if first.suffix == ".py"
               else load_job(first, overrides))
        est = estimate(job, load_circuit(job.circuit_path), Limits.from_env())
    except (ValueError, OSError) as e:
        log.error(str(e))
        return 2
    if a.json:
        print(json.dumps(est, default=str))
        return 3 if est["quantum_required"] else 0
    t = est["time_per_call_s"]
    print(f"{est['qubits']} qubits on {est['device']}: memory {human_bytes(est['memory_bytes'])} of {human_bytes(est['budget_bytes'])} budget; "
          + (f"~{human_time(t)} per call (limit {est['max_call_s']:g} s)" if t else "no time forecast (no history or resources())"))
    print("verdict: " + ("QUANTUM REQUIRED: " + "; ".join(est["reasons"]) if est["quantum_required"] else "runs here"))
    from .findmax import lookup

    for f in lookup(job.circuit_path.name)[:3]:
        print(f"measured max on this computer: {f['max_spins']} spins within {f['threshold_s']:g} s per call "
              f"(stopped by {f['stopped_by']}, {f['when']})")
    return 3 if est["quantum_required"] else 0


def cmd_machine(a: argparse.Namespace) -> int:
    """This computer: specs, measured capacity, and how many qubits fit."""
    from . import hardware
    from .limits import Limits, human_bytes, human_time

    prof = hardware.profile(refresh=a.refresh)
    lim = Limits.from_env()
    if a.json:
        print(json.dumps({"profile": prof, "live": hardware.live(), "limits": lim.describe()}, default=str, indent=2))
        return 0
    for ln in hardware.summary_lines(prof):
        print(ln)
    live = hardware.live()
    print(f"now: {human_bytes(live.get('memory_used_bytes') or 0)} in use, load {live['load'][0]:.1f}")
    print(f"\n{'qubits':>6}  {'memory':>9}  {'fastest gate':>12}  fits")
    for row in hardware.capacity(prof, lim.mem_budget_bytes, sizes=range(10, 35, 2)):
        print(f"{row['qubits']:>6}  {human_bytes(row['need_bytes']):>9}  {human_time(row['min_gate_s']):>12}  "
              + ("yes" if row["fits_budget"] else "no (over budget)" if row["fits_ram"] else "no (over RAM)"))
    return 0


def cmd_findmax(a: argparse.Namespace) -> int:
    """Climb one spin at a time until this computer's performance threshold says stop."""
    from .findmax import find_max

    targets = a.targets or ["circuits/usecase/ising_quench.py", "1.0", "2.0", "40"]
    circuit = Path(targets[0])
    if circuit.suffix != ".py" or not circuit.is_file():
        log.error(f"findmax needs a circuit file with a size option n: {circuit}")
        return 2
    r = find_max(circuit.resolve(), [_value(x) for x in targets[1:]], threshold_s=a.threshold_s,
                 mem_budget_bytes=a.mem_budget_gb * 2**30 if a.mem_budget_gb else None, start=a.start,
                 workers=a.workers, min_efficiency=a.min_efficiency, max_n=a.max_n, device=a.device or "auto")
    report = Path(r["out"]) / "MAX-SPINS.txt"
    if a.json:
        print(json.dumps({k: v for k, v in r.items() if k != "hardware"}, default=str))
    else:
        from . import ui

        text = report.read_text()
        if ui.enabled():
            from rich.panel import Panel
            from rich.text import Text

            head = Text.assemble(("MAX SPINS: ", "bold"), (str(r["max_spins"]), "bold green"),
                                 (f"  within {a.threshold_s:g} s", "dim"))
            ui.out_console().print(Panel(Text(text.split("HOW EACH STEP")[0].split("ANSWER", 1)[-1].strip("─\n ")),
                                         title=head, title_align="left", border_style="green"))
            print("\n".join(ln for ln in text.splitlines()[text.splitlines().index("HOW EACH STEP WAS DECIDED"):]))
        else:
            print(text)
        print(f"saved: {_short(report)}  (climb.json, runs/, telemetry_n*.jsonl) · results/capacity.json")
    return 0 if r["max_spins"] else 1


def cmd_tui(a: argparse.Namespace) -> int:
    try:
        from .tui import run_tui
    except ImportError as e:
        log.error(f"the TUI needs urwid ({e.name}): uv pip install -r requirements/tui.txt (vendored, works offline)")
        return 2
    return run_tui(start=a.start)


def cmd_serve(a: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        log.error("the HTTP API needs the api extra:  pip install -e '.[api]'")
        return 2
    uvicorn.run("app.main:app", host=a.host, port=a.port, reload=a.reload)
    return 0


# --- parser --------------------------------------------------------------------------------------

def _common() -> argparse.ArgumentParser:
    """Logging flags accepted anywhere on the line (before or after the file)."""
    c = argparse.ArgumentParser(add_help=False)
    g = c.add_argument_group("logging")
    g.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS, help="DEBUG logs for every component")
    g.add_argument("-q", "--quiet", action="store_true", default=argparse.SUPPRESS, help="only warnings and errors")
    g.add_argument("--debug", metavar="COMPONENTS", default=argparse.SUPPRESS,
                   help=f"DEBUG for some components: {','.join(COMPONENTS)}")
    g.add_argument("--log-json", metavar="FILE", default=argparse.SUPPRESS, help="also append every log record to FILE")
    g.add_argument("--plain", action="store_true", default=argparse.SUPPRESS, help="plain text output (no colours, tables, spinner)")
    return c


def build_parser() -> argparse.ArgumentParser:
    common = _common()
    p = argparse.ArgumentParser(prog="pennypound", description=__doc__.split("\n\n")[0], parents=[common],
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--version", action="version", version=f"pennypound {__version__} ({ROOT})")
    p.set_defaults(verbose=False, quiet=False, debug=None, log_json=None, plain=False)
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")

    r = sub.add_parser("run", parents=[common], help="run a circuit file with arguments, or input files (the default command)",
                       formatter_class=argparse.RawDescriptionHelpFormatter,
                       description="pennypound [run] CIRCUIT.py [ARG ...] [options]\npennypound [run] INPUT.toml [INPUT.toml ...] [options]")
    r.add_argument("targets", nargs="+", metavar="FILE [ARG]", help="a circuit .py followed by its arguments, or input .toml/.json files")
    g = r.add_argument_group("what to run")
    g.add_argument("--expect", metavar="JSON", help="expected result of a circuit-file call; the run fails if it differs")
    g.add_argument("--tol", type=float, metavar="X", help="absolute tolerance for --expect (default 1e-6)")
    g.add_argument("--kw", action="append", default=[], metavar="KEY=VALUE", help="keyword argument for the circuit call")
    g.add_argument("-o", "--option", action="append", default=[], metavar="KEY=VALUE", help="option for program(dev, **options)")
    g.add_argument("-n", "--repeat", type=int, default=1, metavar="N", help="call N times (timing; result from the last)")
    g.add_argument("--name", help="name for the run directory")
    g = r.add_argument_group("where to run")
    g.add_argument("-d", "--device", help="auto (measured best), lightning.qubit, lightning.kokkos, null.qubit, ...")
    b = g.add_mutually_exclusive_group()
    b.add_argument("-b", "--backline", dest="backline", action="store_true", default=None, help="run over Backline (with --decoder)")
    b.add_argument("--no-backline", dest="backline", action="store_false", help="plain simulator, no decoding")
    g.add_argument("--decoder", help="Backline decoder: hgp, steane, echo")
    g.add_argument("--wires", type=int, help="number of wires")
    g.add_argument("--placement", action="append", default=[], metavar="KEY=VALUE", help="any other placement key")
    g = r.add_argument_group("how to run")
    g.add_argument("--dry-run", action="store_true", help="validate everything, compile nothing")
    g.add_argument("--isolate", action="store_true", help="own process per run (a crash fails the run, not pennypound)")
    g.add_argument("--timeout", type=float, metavar="S", help="kill a run after S seconds (implies --isolate)")
    g.add_argument("-j", "--jobs", type=int, default=1, metavar="N", help="N runs in parallel processes (implies --isolate)")
    g.add_argument("--out", default=str(RUNS), help=f"results root (default {_short(RUNS)})")
    g = r.add_argument_group("classical limits (stop and write QUANTUM-REQUIRED.txt instead of running past them)")
    g.add_argument("--max-wires", type=int, metavar="N", help="hard cap on qubits (env PP_MAX_WIRES)")
    g.add_argument("--mem-budget-gb", type=float, metavar="GB", help="memory the state may use (env PP_MEM_BUDGET_GB; default 50%% of RAM)")
    g.add_argument("--max-call-s", type=float, metavar="S", help="seconds one call may take, measured or forecast (env PP_MAX_CALL_S; default 300)")
    g.add_argument("--json", action="store_true", help="print results as JSON lines instead of the summary")
    g.add_argument("--monitor", dest="monitor", action="store_true", default=None,
                   help="watch the hardware during the run (default: on): live meters, telemetry.jsonl, summary")
    g.add_argument("--no-monitor", dest="monitor", action="store_false", help="don't watch the hardware")
    g.add_argument("--sample-s", type=float, default=0.5, metavar="S", help="hardware sampling interval (default 0.5 s)")
    r.set_defaults(fn=cmd_run)

    s = sub.add_parser("show", parents=[common], help="results of a run (default: the last)")
    s.add_argument("run", nargs="?", default="last", help="last | run name | -N | run directory")
    s.add_argument("--out", default=str(RUNS))
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("logs", parents=[common], help="log of a run (default: the last)")
    s.add_argument("run", nargs="?", default="last", help="last | run name | -N | run directory")
    s.add_argument("--level", default="DEBUG", choices=list(_LEVELS), help="lowest level shown (default DEBUG: everything recorded)")
    s.add_argument("--component", help=f"comma list: {','.join(COMPONENTS)}")
    s.add_argument("--grep", help="only records containing this text")
    s.add_argument("--native", action="store_true", help="also print the captured native stderr (linker, C++)")
    s.add_argument("--out", default=str(RUNS))
    s.set_defaults(fn=cmd_logs)

    s = sub.add_parser("runs", parents=[common], help="recent runs")
    s.add_argument("--last", type=int, default=20)
    s.add_argument("--out", default=str(RUNS))
    s.set_defaults(fn=cmd_runs)

    s = sub.add_parser("new", parents=[common], help="scaffold a runnable circuit file")
    s.add_argument("name")
    s.add_argument("--circuits", default=str(ROOT / "circuits"))
    s.set_defaults(fn=cmd_new)

    s = sub.add_parser("list", parents=[common], help="circuit and input files")
    s.add_argument("--circuits", default=str(ROOT / "circuits"))
    s.add_argument("--inputs", default=str(ROOT / "inputs"))
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("info", parents=[common], help="versions, decoders, Backline availability")
    s.set_defaults(fn=cmd_info)

    s = sub.add_parser("doctor", parents=[common], help="component checks, no compile")
    s.add_argument("--only", help="comma list of checks")
    s.add_argument("--skip", nargs="*", default=None, help="checks to skip")
    s.add_argument("--json", action="store_true")
    s.add_argument("--components", action="store_true", help="list log components and exit")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("lifecycle", parents=[common], help="end-to-end scenario files")
    s.add_argument("scenarios", nargs="*")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--fail-fast", action="store_true")
    s.add_argument("--out", default=str(ROOT / "results" / "lifecycle"))
    s.add_argument("--list", action="store_true")
    s.set_defaults(fn=cmd_lifecycle)

    s = sub.add_parser("capacity", parents=[common], help="would this run fit here? memory, forecast time, verdict (no run)")
    s.add_argument("targets", nargs="+", metavar="FILE [ARG]")
    s.add_argument("-o", "--option", action="append", default=[], metavar="KEY=VALUE")
    s.add_argument("-d", "--device")
    s.add_argument("--max-wires", type=int)
    s.add_argument("--mem-budget-gb", type=float)
    s.add_argument("--max-call-s", type=float)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_capacity)

    s = sub.add_parser("findmax", parents=[common], help="climb one spin at a time: the most this computer can do within a threshold",
                       description="pennypound findmax [CIRCUIT.py ARG ...] [--threshold-s S] [--workers N] ...\n"
                                   "Default: circuits/usecase/ising_quench.py 1.0 2.0 40 (h, t, steps); size option n climbs.")
    s.add_argument("targets", nargs="*", metavar="CIRCUIT [ARG]")
    s.add_argument("--threshold-s", type=float, default=30.0, help="performance threshold: seconds one call may take (default 30)")
    s.add_argument("--workers", type=int, default=1, help="simulations running at once (they share memory bandwidth)")
    s.add_argument("--start", type=int, default=10, help="first size to try (default 10)")
    s.add_argument("--max-n", type=int, default=40, help="never try more than this (default 40)")
    s.add_argument("--mem-budget-gb", type=float, help="memory all workers may use (default half of RAM)")
    s.add_argument("--min-efficiency", type=float, default=0.20, help="stop if bandwidth efficiency falls below this (default 0.20)")
    s.add_argument("-d", "--device")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_findmax)

    s = sub.add_parser("machine", parents=[common], help="this computer: specs, measured capacity, qubits that fit")
    s.add_argument("--refresh", action="store_true", help="re-measure bandwidth and compute")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_machine)

    s = sub.add_parser("tui", parents=[common], help="interactive terminal UI: pick, run and inspect circuits")
    s.add_argument("start", nargs="?", help="circuit or input file to select at start")
    s.set_defaults(fn=cmd_tui)

    s = sub.add_parser("serve", parents=[common], help="HTTP API (needs the api extra)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(fn=cmd_serve)
    return p


def _implicit_run(argv: list[str]) -> list[str]:
    """`pennypound FILE ...` means `pennypound run FILE ...`."""
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in ("--debug", "--log-json"):  # global flags that take a value: skip it too
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        if tok in SUBCOMMANDS:
            return argv
        if tok.endswith((".py", ".toml", ".json")) or Path(tok).exists() or "*" in tok:
            return [*argv[:i], "run", *argv[i:]]
        return argv
    return argv


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    a = parser.parse_args(_implicit_run(argv))
    if not getattr(a, "fn", None):
        parser.print_help()
        return 2
    level = "WARNING" if a.quiet else None
    debug = "all" if a.verbose else a.debug
    # Through the environment as well, so isolated child processes (runtime.py) log the same way.
    if a.plain:
        os.environ["PP_PLAIN"] = "1"
    if level:
        os.environ["PP_LOG_LEVEL"] = level
    if debug:
        os.environ["PP_DEBUG"] = debug
    setup(level, a.log_json, debug)
    return a.fn(a)


def run_file(path: str) -> None:
    """For `if __name__ == "__main__"` in a circuit file: `python circuits/x.py 0.7 -v` == `pennypound circuits/x.py 0.7 -v`."""
    sys.exit(main(["run", path, *sys.argv[1:]]))


if __name__ == "__main__":
    sys.exit(main())
