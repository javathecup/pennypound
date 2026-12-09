"""Classical-resource guard: hard limits on the state-vector simulator, and the QUANTUM-REQUIRED report.

A state-vector simulator (lightning.qubit / lightning.kokkos) stores 2^n complex amplitudes, so every
qubit doubles memory and time. Large circuits run on lightning.qubit (device="auto" switches to it
above 16 wires); this module puts hard limits in front of it:

    max_wires       PP_MAX_WIRES      --max-wires       hard cap on qubits (default: none)
    mem_budget_gb   PP_MEM_BUDGET_GB  --mem-budget-gb   memory the state may use (default: 50% of RAM)
    max_call_s      PP_MAX_CALL_S     --max-call-s      seconds one call may take (default: 300)

Checked twice:
    preflight   before compiling: exact memory need (2^n x 16 bytes x overhead) and a time forecast
                fitted from this machine's own earlier runs of the same circuit (results/**/result.json)
    in flight   after each call: if one took longer than max_call_s, the remaining calls are skipped

When a limit is hit the run stops with status "quantum-required" (CLI exit code 3) and a report is
written to the run directory and to results/QUANTUM-REQUIRED.txt:
    1. what was asked and which limit stopped it
    2. telemetry: where this machine got to with the same circuit (measured)
    3. classical forecast: what the requested size needs, here and on bigger machines
    4. theoretical quantum-hardware forecast: logical qubits, gates, depth, runtime, and the
       error-correction overhead, under the assumptions printed in the report

The quantum numbers are order-of-magnitude textbook estimates (assumptions below are explicit and
editable), not a benchmark of any real machine.
"""
from __future__ import annotations

import inspect
import json
import math
import os
import platform
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .obs import get

log = get("limits")

ROOT = Path(__file__).resolve().parent.parent
BYTES_PER_AMPLITUDE = 16      # complex128
WORKSPACE_OVERHEAD = 2.0      # simulator scratch space on top of the state (measured order, conservative)

# Theoretical quantum hardware (order-of-magnitude assumptions; edit to explore).
QPU = {
    "gate_time_2q_s": 100e-9,       # two-qubit gate, superconducting-class
    "gate_time_1q_s": 25e-9,
    "measure_time_s": 1e-6,
    "error_2q": 1e-3,               # physical error per two-qubit gate (good current devices)
    "error_1q": 1e-4,
    "precision": 0.01,              # wanted statistical precision of each expectation value
    "surface_code_threshold": 1e-2,
    "code_cycle_s": 1e-6,           # one surface-code error-correction round
    "target_failure": 0.01,         # acceptable chance the whole fault-tolerant run fails
}


@dataclass
class Limits:
    max_wires: int | None
    mem_budget_bytes: float
    max_call_s: float
    sources: dict | None = None  # where each value came from: "--max-wires / PP_MAX_WIRES" or "default ..."

    @classmethod
    def from_env(cls) -> "Limits":
        ram = machine()["memory_bytes"]
        mw = os.environ.get("PP_MAX_WIRES") or None  # empty (e.g. passed through docker.sh) = unset
        mb = os.environ.get("PP_MEM_BUDGET_GB") or None
        mc = os.environ.get("PP_MAX_CALL_S") or None
        src = {"max_wires": "set by --max-wires / PP_MAX_WIRES (or a scenario's limits)" if mw else "default: no cap",
               "mem_budget": "set by --mem-budget-gb / PP_MEM_BUDGET_GB" if mb else "default: half of this computer's RAM",
               "max_call_s": "set by --max-call-s / PP_MAX_CALL_S" if mc else "default: 300 s"}
        return cls(int(mw) if mw else None, float(mb) * 2**30 if mb else 0.5 * ram, float(mc) if mc else 300.0, src)

    def max_wires_by_memory(self) -> int:
        return int(math.log2(self.mem_budget_bytes / (BYTES_PER_AMPLITUDE * WORKSPACE_OVERHEAD)))

    def describe(self) -> dict:
        return {"max_wires": self.max_wires, "mem_budget_gb": round(self.mem_budget_bytes / 2**30, 2),
                "max_wires_by_memory": self.max_wires_by_memory(), "max_call_s": self.max_call_s}


_MACHINE: dict | None = None


def machine() -> dict:
    global _MACHINE
    if _MACHINE is None:
        info = {"system": platform.system(), "machine": platform.machine(), "chip": platform.processor() or "?",
                "memory_bytes": float(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))}
        if info["system"] == "Darwin":
            try:
                info["chip"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                              text=True, timeout=2).stdout.strip() or info["chip"]
            except (OSError, subprocess.TimeoutExpired):
                pass
        _MACHINE = info
    return _MACHINE


def state_bytes(n: int) -> float:
    return (2**n) * BYTES_PER_AMPLITUDE * WORKSPACE_OVERHEAD


def human_bytes(b: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB"):
        if b < 1024 or unit == "EiB":
            return f"{b:.3g} {unit}"
        b /= 1024
    return f"{b:.3g} EiB"


def human_time(s: float) -> str:
    for unit, size in (("years", 3.156e7), ("days", 86400), ("h", 3600), ("min", 60), ("s", 1)):
        if s >= size:
            return f"{s / size:.3g} {unit}"
    if s >= 1e-3:
        return f"{s * 1e3:.3g} ms"
    return f"{s * 1e6:.3g} µs"


# --- circuit resources ---------------------------------------------------------------------------

def resources(mod, options: dict, args: list) -> dict | None:
    """Gate counts from the circuit file's optional resources(*args, **options) hook."""
    fn = getattr(mod, "resources", None)
    if not callable(fn):
        return None
    params = inspect.signature(fn).parameters
    try:
        return fn(*args, **{k: v for k, v in options.items() if k in params})
    except Exception as e:  # noqa: BLE001 - resources are optional
        log.debug("resources() failed", error=str(e))
        return None


# --- telemetry: what this machine already did with this circuit ----------------------------------

def history(circuit: Path, mod) -> list[dict]:
    """Per-gate time at each size, from every earlier run of the same circuit file on this machine."""
    points: dict[int, dict] = {}
    for f in (ROOT / "results").rglob("result.json"):
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if Path(r.get("circuit", "")).name != circuit.name or not r.get("calls") or r.get("error"):
            continue
        if r.get("host", {}).get("system") != platform.system():
            continue  # container runs are a different machine
        wires = (r.get("placement") or {}).get("wires")
        if not wires:
            continue
        per_gate = []
        for i, c in enumerate(r["calls"]):
            times = c.get("ms", [])[1:] if i == 0 else c.get("ms", [])  # first call includes the compile
            res = resources(mod, r.get("options", {}), c.get("args", []))
            if times and res and res.get("gates"):
                per_gate.append(min(times) / 1e3 / res["gates"])
        if not per_gate:
            continue
        s = sorted(per_gate)[len(per_gate) // 2]
        best = points.get(wires)
        if best is None or s < best["s_per_gate"]:
            prev = points.get(wires, {})
            points[wires] = {"wires": wires, "s_per_gate": s, "device": r["placement"].get("device"),
                             "started": r.get("started"), "run_dir": r.get("run_dir"),
                             "runs": prev.get("runs", 0), "checks_ok": prev.get("checks_ok", 0), "checks": prev.get("checks", 0)}
        agg = points.get(wires)
        if agg is not None:
            agg["runs"] += 1
            agg["checks"] += sum(c.get("ok") is not None for c in r["calls"])
            agg["checks_ok"] += sum(c.get("ok") is True for c in r["calls"])
    return [points[k] for k in sorted(points)]


def scaling(hist: list[dict]) -> tuple[float, str]:
    """Time growth factor per extra qubit, fitted from the two largest measured sizes."""
    if len(hist) < 2:
        return 2.0, "assumed 2.0 (not enough history: run smaller sizes first, e.g. magnet.py cost)"
    a, b = hist[-2], hist[-1]
    f = (b["s_per_gate"] / a["s_per_gate"]) ** (1 / (b["wires"] - a["wires"]))
    return min(max(f, 1.5), 2.5), f"fitted from {a['wires']} and {b['wires']} qubits on this machine"


# --- forecasts -----------------------------------------------------------------------------------

def classical_forecast(n: int, res: dict | None, hist: list[dict], factor: float) -> dict:
    out: dict[str, Any] = {"state_memory": human_bytes(state_bytes(n))}
    if res and hist:
        top = hist[-1]
        s_gate = top["s_per_gate"] * factor ** (n - top["wires"])
        out["time_per_call_s"] = s_gate * res["gates"]
    machines = {"this Mac (50% of RAM)": 0.5 * machine()["memory_bytes"], "1 TB server": 2**40,
                "large cluster (1 PB)": 2**50, "biggest supercomputers (~10 PB)": 10 * 2**50}
    out["largest_on"] = {k: int(math.log2(v / (BYTES_PER_AMPLITUDE * WORKSPACE_OVERHEAD))) for k, v in machines.items()}
    return out


def quantum_forecast(n: int, res: dict | None) -> dict:
    q = QPU
    out: dict[str, Any] = {"logical_qubits": n}
    if not res:
        out["note"] = "circuit has no resources() hook: gate counts unknown"
        return out
    g2, g1, depth = res.get("two_qubit_gates", 0), res.get("gates", 0) - res.get("two_qubit_gates", 0), res.get("depth", 0)
    shots = math.ceil(1 / q["precision"] ** 2)
    shot_s = depth * q["gate_time_2q_s"] + q["measure_time_s"]
    fidelity = (1 - q["error_2q"]) ** g2 * (1 - q["error_1q"]) ** g1
    out.update(gates=res.get("gates"), two_qubit_gates=g2, depth=depth, shots=shots,
               noisy={"time_per_shot_s": shot_s, "total_time_s": shot_s * shots, "circuit_fidelity": fidelity})
    # Fault tolerant: smallest odd surface-code distance d with total logical failure < target.
    ops = max(1, n * depth)
    ratio = q["error_2q"] / q["surface_code_threshold"]
    d = 3
    while 0.1 * ratio ** ((d + 1) / 2) * ops > q["target_failure"] and d < 99:
        d += 2
    phys = 2 * d * d * n
    ft_shot = depth * d * q["code_cycle_s"]
    out["fault_tolerant"] = {"code_distance": d, "physical_qubits": phys, "time_per_shot_s": ft_shot,
                             "total_time_s": ft_shot * shots,
                             "note": "lower bound: ignores routing and the magic-state factories rotation gates need"}
    return out


# --- the guard -----------------------------------------------------------------------------------

def preflight(job, mod, limits: Limits) -> dict | None:
    """None if the job may run; otherwise a verdict describing which limit it would exceed."""
    n = job.placement.get("wires") or 0
    reasons = []
    if limits.max_wires is not None and n > limits.max_wires:
        reasons.append(f"{n} qubits > max_wires {limits.max_wires}")
    if state_bytes(n) > limits.mem_budget_bytes:
        reasons.append(f"state needs {human_bytes(state_bytes(n))} > memory budget {human_bytes(limits.mem_budget_bytes)}")
    res_calls = [resources(mod, job.options, c["args"]) for c in job.calls]
    hist = history(job.circuit_path, mod)
    factor, how = scaling(hist)
    worst = None
    for c, res in zip(job.calls, res_calls):
        fc = classical_forecast(n, res, hist, factor)
        t = fc.get("time_per_call_s")
        if t is not None and (worst is None or t > worst[1]):
            worst = (c, t, res)
    if worst and worst[1] > limits.max_call_s:
        reasons.append(f"forecast {human_time(worst[1])} for call {worst[0]['label']!r} > max_call_s {limits.max_call_s:g} s "
                       f"(scaling x{factor:.2f}/qubit, {how})")
    if not reasons:
        if worst:
            log.debug("preflight ok", wires=n, forecast_s=worst[1], limit_s=limits.max_call_s)
        return None
    pick = worst or (job.calls[0], None, res_calls[0] if res_calls else None)
    return {"stage": "preflight", "reasons": reasons, "wires": n, "call": pick[0], "resources": pick[2],
            "history": hist, "factor": factor, "factor_how": how, "_mod": mod}


def in_flight(job, mod, call: dict, seconds: float, done: list[dict], limits: Limits,
              includes_compile: bool = False) -> dict | None:
    if seconds <= limits.max_call_s:
        return None
    hist = history(job.circuit_path, mod)
    factor, how = scaling(hist)
    note = " (includes Catalyst's compile on this first call)" if includes_compile else ""
    return {"stage": "in flight", "reasons": [f"call {call['label']!r} took {human_time(seconds)}{note} > max_call_s {limits.max_call_s:g} s"],
            "wires": job.placement.get("wires"), "call": call, "resources": resources(mod, job.options, call["args"]),
            "history": hist, "factor": factor, "factor_how": how, "completed_calls": len(done), "measured_s": seconds,
            "_mod": mod}


def explain_call(mod, options: dict, args: list) -> list[tuple]:
    """(name, value, meaning) for each parameter: the circuit's explain() hook, else names from resources()."""
    fn = getattr(mod, "explain", None) if mod is not None else None
    if callable(fn):
        try:
            params = inspect.signature(fn).parameters
            return list(fn(*args, **{k: v for k, v in options.items() if k in params}))
        except Exception:  # noqa: BLE001
            pass
    names = list(inspect.signature(mod.resources).parameters) if mod is not None and callable(getattr(mod, "resources", None)) else []
    rows = [(names[i] if i < len(names) else f"arg {i + 1}", v, "") for i, v in enumerate(args)]
    return rows + [(k, v, "option") for k, v in options.items()]


def constraint_rows(n: int, t_call: float | None, t_basis: str, limits: Limits) -> list[dict]:
    """Every limit, its value and source, what this request needs, the condition, and whether it passed."""
    need_mem = state_bytes(n)
    src = limits.sources or {}
    rows = [{"name": "qubit cap", "limit": str(limits.max_wires) if limits.max_wires is not None else "none",
             "source": src.get("max_wires", ""), "needs": f"{n} qubits",
             "condition": f"{n} ≤ {limits.max_wires}" if limits.max_wires is not None else "no cap set",
             "ok": limits.max_wires is None or n <= limits.max_wires},
            {"name": "memory budget", "limit": human_bytes(limits.mem_budget_bytes), "source": src.get("mem_budget", ""),
             "needs": f"{human_bytes(need_mem)} (2^{n} × 16 B × 2 workspace)",
             "condition": f"{human_bytes(need_mem)} ≤ {human_bytes(limits.mem_budget_bytes)}",
             "ok": need_mem <= limits.mem_budget_bytes},
            {"name": "time per call", "limit": f"{limits.max_call_s:g} s", "source": src.get("max_call_s", ""),
             "needs": f"~{human_time(t_call)} per call" + (f" ({t_basis})" if t_basis else "") if t_call is not None
                      else "no forecast (no measurements)",
             "condition": f"{human_time(t_call)} ≤ {limits.max_call_s:g} s" if t_call is not None else "not checkable",
             "ok": t_call is None or t_call <= limits.max_call_s}]
    return rows


def _circuit_blurb(path: Path) -> str:
    import ast

    try:
        doc = ast.get_docstring(ast.parse(path.read_text())) or ""
    except (OSError, SyntaxError):
        return ""
    first = doc.strip().split("\n\n")[0].replace("\n", " ")
    return first.split(": ", 1)[1] if ": " in first[:40] else first


def _flat(v) -> list[float]:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return [float(v)]
    if isinstance(v, (list, tuple)):
        return [x for item in v for x in _flat(item)]
    return []


def _converged(points: list[dict], tol: float = 1e-3) -> float | None:
    """Largest difference between measured results across sizes, if every value agrees within tol."""
    vals = [_flat(pt.get("result")) for pt in points]
    if len(vals) < 2 or not vals[0] or any(len(v) != len(vals[0]) for v in vals):
        return None
    diff = max(abs(a - b) for col in zip(*vals) for a in col for b in col)
    return max(diff, 1e-15) if diff <= tol else None


def _short_json(v, width: int = 60) -> str:
    t = json.dumps(v, default=str)
    if isinstance(v, list) and all(isinstance(x, float) for x in v):
        t = "[" + ", ".join(f"{x:.4f}" for x in v) + "]"
    return t if len(t) <= width else t[: width - 1] + "…"


def _bar(value: float, top: float, width: int = 28, log: bool = False) -> str:
    if value <= 0 or top <= 0:
        return ""
    frac = (math.log10(value) - math.log10(top) + 6) / 6 if log else value / top  # log: 6 decades
    n = max(1, min(width, round(frac * width)))
    return "█" * n


def _wrap(text: str, indent: str = "   ", width: int = 96) -> list[str]:
    import textwrap

    return textwrap.wrap(text, width=width, initial_indent=indent, subsequent_indent=indent)


def _kv(label: str, text: str, label_width: int = 14, width: int = 96) -> list[str]:
    """'   label         text that wraps under itself'"""
    import textwrap

    head = "   " + label.ljust(label_width)
    return textwrap.wrap(text, width=width, initial_indent=head, subsequent_indent=" " * len(head)) or [head]


def _peak_rss_bytes() -> float:
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return float(peak if platform.system() == "Darwin" else peak * 1024)  # macOS: bytes, Linux: KiB


def calibrate(job, mod, limits: Limits, verdict: dict) -> list[dict]:
    """Measure, in this run, the same call at the largest sizes that fit, so the forecast rests on
    measurements of this exact circuit, arguments and simulator. Budget PP_CALIBRATE_S (default 30 s);
    PP_CALIBRATE=0 skips it. Needs a size option ("n") on the circuit."""
    if os.environ.get("PP_CALIBRATE", "1").lower() in ("0", "false", "no") or "n" not in job.options:
        return []
    from .jobs import build_device, to_jsonable

    budget = float(os.environ.get("PP_CALIBRATE_S", "30"))
    n, args = verdict["wires"], verdict["call"]["args"]
    hist, factor = verdict["history"], verdict["factor"]
    from . import hardware

    bw = (hardware.profile().get("memory_bandwidth_gbs") or 50) * 1e9

    def cost(k: int) -> float | None:  # compile + 3 calls, predicted
        res = resources(mod, {**job.options, "n": k}, args)
        if not res:
            return None
        if hist:
            per = hist[-1]["s_per_gate"] * factor ** (k - hist[-1]["wires"]) * res["gates"]
        else:
            per = 3 * 2 * 2**k * BYTES_PER_AMPLITUDE / bw * res["gates"]  # 3x the memory-bandwidth floor
        return 1.0 + 3 * per

    fits = [k for k in range(n - 1, 3, -1) if state_bytes(k) <= limits.mem_budget_bytes
            and (limits.max_wires is None or k <= limits.max_wires)]
    top = next((k for k in fits if (cost(k) or 1e9) <= budget / 2), None)
    if top is None:
        return []
    ladder = [k for k in (top - 4, top - 2, top) if k >= 4]
    if sum(cost(k) or 0 for k in ladder) > budget:
        ladder = ladder[-2:]
    device = job.placement.get("device")
    points, start = [], time.perf_counter()
    log.info("measuring on this computer: same call at smaller sizes", sizes=",".join(map(str, ladder)),
             device=device, budget_s=budget)
    for k in ladder:
        if time.perf_counter() - start > budget:
            log.info("measurement budget used up", stopped_before=k)
            break
        opts = {**job.options, "n": k}
        res = resources(mod, opts, args)
        try:
            t0 = time.perf_counter()
            prog = mod.program(build_device({**job.placement, "wires": k, "device": device}), **opts)
            first_t = time.perf_counter()
            value = to_jsonable(prog(*args))
            first = time.perf_counter() - first_t
            steady = []
            for _ in range(2):
                t = time.perf_counter()
                prog(*args)
                steady.append(time.perf_counter() - t)
        except Exception as e:  # noqa: BLE001 - a failed probe just ends the ladder
            log.warning("measurement failed", wires=k, error=str(e))
            break
        st = min(steady)
        pt = {"wires": k, "device": device, "args": args, "result": value, "first_call_s": first,
              "compile_s": max(0.0, first - st), "steady_s": st, "gates": (res or {}).get("gates"),
              "s_per_gate": st / res["gates"] if res and res.get("gates") else None,
              "peak_rss_bytes": _peak_rss_bytes(), "build_s": first_t - t0}
        points.append(pt)
        log.info("measured", wires=k, per_call=human_time(st), compile=human_time(pt["compile_s"]),
                 result=json.dumps(value)[:60])
    return points


def write_report(job, verdict: dict, limits: Limits, run_dir: Path | None) -> Path:
    """QUANTUM-REQUIRED.txt (+ .json): an explanation someone new can read top to bottom."""
    from . import hardware

    n = verdict["wires"]
    res = verdict.get("resources")
    hist = verdict["history"]
    factor = verdict["factor"]
    cf = classical_forecast(n, res, hist, factor)
    qf = quantum_forecast(n, res)
    prof = hardware.profile()
    live = hardware.live()
    bw = (prof.get("memory_bandwidth_gbs") or 0) * 1e9
    top = hist[-1] if hist else None
    done_calls = verdict.get("completed_calls", 0)
    run_pts = [pt for pt in (verdict.get("calibration") or []) if pt.get("s_per_gate")]
    if run_pts:
        if len(run_pts) >= 2:
            a_, b_ = run_pts[-2], run_pts[-1]
            factor = min(max((b_["s_per_gate"] / a_["s_per_gate"]) ** (1 / (b_["wires"] - a_["wires"])), 1.5), 2.6)
            basis_how = f"fitted from this run's measurements at {a_['wires']} and {b_['wires']} qubits"
        else:
            basis_how = f"one size measured in this run; growth per qubit from earlier runs ({verdict['factor_how']})"
        spg, k0 = run_pts[-1]["s_per_gate"], run_pts[-1]["wires"]
        if res:
            cf["time_per_call_s"] = spg * factor ** (n - k0) * res["gates"]
    elif top:
        spg, k0, basis_how = top["s_per_gate"], top["wires"], f"earlier runs on this computer ({verdict['factor_how']})"
    else:
        spg, k0, basis_how = None, None, "no measurements: growth assumed ×2 per qubit"
    q = QPU
    L: list[str] = []
    w = L.append
    rule = "─" * 96

    # ---------------------------------------------------------------------------------------------
    w("QUANTUM REQUIRED")
    w("═" * 96)
    w(f"{time.strftime('%Y-%m-%d %H:%M:%S')} · {prof.get('chip')} · {job.name} · {n} qubits")
    w("")
    w("IN ONE MINUTE")
    w(rule)
    what = _circuit_blurb(job.circuit_path)
    for ln in _kv("You asked", f"{what or job.circuit_path.name} ({n} qubits)"):
        w(ln)
    if run_pts:
        done_txt = (f"this run measured the same call at {', '.join(str(pt['wires']) for pt in run_pts)} qubits on "
                    f"{run_pts[-1]['device']}; the largest took {human_time(run_pts[-1]['steady_s'])} per call "
                    f"(result {_short_json(run_pts[-1]['result'])})")
        if top:
            done_txt += f". Earlier runs on this computer reached {top['wires']} qubits"
    elif top:
        done_txt = (f"no measurements in this run (PP_CALIBRATE=0 or no size option); earlier runs on this computer "
                    f"reached {top['wires']} qubits ({sum(h['runs'] for h in hist)} runs)")
    else:
        done_txt = "nothing measured for this circuit on this computer yet"
    if done_calls:
        done_txt += f"; this run finished {done_calls} call(s) before it stopped"
    if run_pts and _converged(run_pts):
        done_txt += (f". The answer was identical at every measured size, so {run_pts[-1]['wires']} qubits already "
                     f"answers this question")
    for ln in _kv("Completed", done_txt):
        w(ln)
    t_tmp = cf.get("time_per_call_s")
    hit_rows = [c for c in constraint_rows(n, t_tmp, "", limits) if not c["ok"]]
    why = "; ".join(f"{c['name']} hit ({c['condition']} is false)" for c in hit_rows) or verdict["reasons"][0]
    for ln in _kv("Couldn't do", f"{n} qubits: {why}"):
        w(ln)
    if "time_per_call_s" in cf:
        for ln in _kv("Would need", f"{cf['state_memory']} of memory and ~{human_time(cf['time_per_call_s'])} per call on this computer "
                                    f"(extrapolated from {'this run' if run_pts else 'earlier runs'})"):
            w(ln)
    if "fault_tolerant" in qf:
        ft = qf["fault_tolerant"]
        for ln in _kv("Quantum", f"{n} logical qubits; with error correction ~{ft['physical_qubits']:,} physical qubits and "
                                 f"~{human_time(ft['total_time_s'])} for all {qf['shots']:,} shots (theoretical estimate)"):
            w(ln)
    w("")

    # ---------------------------------------------------------------------------------------------
    w("THE EXPERIMENT AND THE LIMITS IT HIT")
    w(rule)
    mod_ = verdict.get("_mod")
    params = explain_call(mod_, job.options, verdict["call"]["args"])
    w(f"   circuit    {job.circuit_path.name}   ·   simulator {job.placement.get('device')}   ·   run '{job.name}'")
    w(f"   {'parameter':<11} {'value':>10}   meaning")
    for name, value, meaning in params:
        w(f"   {name:<11} {str(value):>10}   {meaning}")
    w("")
    t_basis = "from this run" if run_pts else "from earlier runs" if top else ""
    crow = constraint_rows(n, cf.get("time_per_call_s"), t_basis, limits)
    w(f"   {'constraint':<14} {'limit':>9}   {'this request needs':<44} result")
    for c in crow:
        w(f"   {c['name']:<14} {c['limit']:>9}   {c['needs']:<44} {'✓ ok' if c['ok'] else '✗ HIT'}")
    w("")
    w("   conditions checked (and where each limit's value came from):")
    for c in crow:
        mark = "✓" if c["ok"] else "✗"
        w(f"   {mark} {c['name']:<14} {c['condition']:<24} limit {c['source']}")
    hit = [c["name"] for c in crow if not c["ok"]]
    w(f"   → stopped by: {', '.join(hit) if hit else verdict['reasons'][0]}"
      + ("" if verdict["stage"] == "preflight" else " (measured while running)"))
    w("")

    # ---------------------------------------------------------------------------------------------
    w("1. THIS COMPUTER")
    w(rule)
    for ln in hardware.summary_lines(prof):
        w(f"   {ln}")
    if live.get("memory_used_bytes"):
        w(f"   right now: {human_bytes(live['memory_used_bytes'])} of memory in use · load "
          f"{live['load'][0]:.1f} (1 min) on {prof.get('logical_cpus')} CPUs")
    w(f"   simulator budget: {human_bytes(limits.mem_budget_bytes)} → at most {limits.max_wires_by_memory()} qubits")
    w("")
    for ln in _wrap("Why these numbers matter: a state-vector simulator keeps 2^n complex numbers (16 bytes each) for "
                    "n qubits and touches all of them on every gate. So memory decides how many qubits fit, and memory "
                    "bandwidth (how fast data moves) decides how fast each gate runs, more than raw compute does."):
        w(ln)
    w("")

    # ---------------------------------------------------------------------------------------------
    w("2. WHAT YOU ASKED FOR")
    w(rule)
    w(f"   circuit   {job.circuit_path.relative_to(ROOT) if job.circuit_path.is_relative_to(ROOT) else job.circuit_path}")
    if what:
        for ln in _kv("meaning", what, label_width=10):
            w(ln)
    named = ", ".join(f"{nm}={val}" for nm, val, _ in explain_call(verdict.get("_mod"), job.options, verdict["call"]["args"]))
    w(f"   call      {named}")
    w(f"   size      {n} qubits → 2^{n} = {2**n:,} numbers to track ({human_bytes(2**n * BYTES_PER_AMPLITUDE)} of state)")
    if res:
        w(f"   work      {res['gates']:,} gates per call ({res.get('two_qubit_gates', 0):,} link two qubits), depth {res.get('depth', 0):,}")
    w(f"   device    {job.placement.get('device')} (the CPU state-vector simulator used for large circuits)")
    w("")

    # ---------------------------------------------------------------------------------------------
    w("3. WHY IT STOPPED")
    w(rule)
    stage = ("before starting (preflight): the forecast showed it would go past a limit" if verdict["stage"] == "preflight"
             else "while running: a call actually went past the time limit")
    w(f"   when      {stage}")
    for r in verdict["reasons"]:
        for ln in _kv("reason", r, label_width=10):
            w(ln)
    if run_pts and verdict["stage"] == "preflight" and "time_per_call_s" in cf:
        still = cf["time_per_call_s"] > limits.max_call_s
        for ln in _kv("measured", f"the stop was decided from earlier runs; this run then measured the same call at "
                                  f"{', '.join(str(pt['wires']) for pt in run_pts)} qubits, giving ~{human_time(cf['time_per_call_s'])} "
                                  f"per call at {n}: " + ("still over the limit, so the stop stands." if still else
                                  "now within the limit, so the earlier estimate was pessimistic: rerun it."), label_width=10):
            w(ln)
    w("   the limits, and what each one means:")
    w(f"     qubit cap       {limits.max_wires if limits.max_wires is not None else 'none':<10} a hard ceiling you (or a scenario) set: --max-wires")
    w(f"     memory budget   {human_bytes(limits.mem_budget_bytes):<10} how much RAM the simulation may use (default: half): --mem-budget-gb")
    w(f"     time per call   {limits.max_call_s:<10g} seconds one run of the circuit may take, measured or forecast: --max-call-s")
    w("")

    # ---------------------------------------------------------------------------------------------
    if run_pts:
        w("4. WHAT THIS RUN MEASURED (the same call, at the largest sizes that fit)")
        w(rule)
        w(f"   {'qubits':>6}  {'compile':>9}  {'per call':>10}  {'per gate':>10}  {'peak memory':>11}  result")
        for pt in run_pts:
            w(f"   {pt['wires']:>6}  {human_time(pt['compile_s']):>9}  {human_time(pt['steady_s']):>10}  "
              f"{human_time(pt['s_per_gate']):>10}  {human_bytes(pt['peak_rss_bytes']):>11}  {_short_json(pt['result'], 40)}")
        if "time_per_call_s" in cf and res:
            w(f"   {n:>6}  {'':>9}  {'~' + human_time(cf['time_per_call_s']):>10}  "
              f"{'~' + human_time(cf['time_per_call_s'] / res['gates']):>10}  {cf['state_memory']:>11}  ← forecast (not run)")
        w("")
        for ln in _wrap(f"Growth per extra qubit: ×{factor:.2f} ({basis_how}). In theory ×2: twice the numbers to move. "
                        "Every estimate below is extrapolated from these measurements of this exact call. Peak memory is "
                        "the whole process (Python, JAX, Catalyst), so it only grows noticeably once the state itself is large."):
            w(ln)
        if bw:
            pt = run_pts[-1]
            eff = 2 * 2 ** pt["wires"] * BYTES_PER_AMPLITUDE / pt["s_per_gate"] / bw
            for ln in _wrap(f"At {pt['wires']} qubits each gate moved the whole state through memory at ~{eff * 100:.0f}% of this "
                            "computer's measured bandwidth: the simulator is limited by moving data, not by arithmetic."):
                w(ln)
        conv = _converged(run_pts)
        if conv:
            for ln in _wrap(f"Notice: the measured result is the same at {', '.join(str(pt['wires']) for pt in run_pts)} qubits "
                            f"(differences ≤ {conv:.0e}). For these parameters the answer has stopped depending on the ring's "
                            f"size, so a {run_pts[-1]['wires']}-qubit run already gives the {n}-qubit answer; the bigger run "
                            "would cost far more without changing it. (Longer times need bigger rings: see DEMO_MAGNET.md C1.)"):
                w(ln)
        if top:
            w(f"   earlier runs of this circuit here: up to {top['wires']} qubits, {sum(h['runs'] for h in hist)} runs, "
              f"{sum(h['checks_ok'] for h in hist)}/{sum(h['checks'] for h in hist)} checks matched exact physics")
        w("")
    if not run_pts:
        w("4. WHAT WAS COMPLETED (earlier runs on this computer)")
        w(rule)
    if hist and not run_pts:
        biggest = max(h["s_per_gate"] for h in hist)
        w(f"   {'qubits':>6}  {'time per gate':>13}  {'state':>9}  {'runs':>4}  {'checks':>7}  growth (log scale)")
        for h in hist:
            chk = f"{h['checks_ok']}/{h['checks']}" if h["checks"] else "-"
            w(f"   {h['wires']:>6}  {human_time(h['s_per_gate']):>13}  {human_bytes(2**h['wires'] * BYTES_PER_AMPLITUDE):>9}  "
              f"{h['runs']:>4}  {chk:>7}  {_bar(h['s_per_gate'], biggest * factor ** (n - top['wires']), log=True)}")
        if "time_per_call_s" in cf and res:
            fgate = cf["time_per_call_s"] / res["gates"]
            w(f"   {n:>6}  {human_time(fgate):>13}  {human_bytes(2**n * BYTES_PER_AMPLITUDE):>9}  {'-':>4}  {'-':>7}  "
              f"{_bar(fgate, fgate, log=True)}  ← forecast (not run)")
        w("")
        w(f"   Each extra qubit multiplied the time by ×{factor:.2f} ({verdict['factor_how']}). In theory it's ×2:")
        w("   twice the numbers to move. 'checks' counts results that matched an independent exact calculation.")
        if bw and top:
            eff = 2 * 2 ** top["wires"] * BYTES_PER_AMPLITUDE / top["s_per_gate"] / bw
            w(f"   At {top['wires']} qubits each gate moved the whole state through memory at ~{eff * 100:.0f}% of this "
              f"computer's measured bandwidth:")
            w("   the simulator is limited by moving data, not by arithmetic.")
    elif not run_pts:
        w("   no earlier runs of this circuit here. Run smaller sizes first (e.g. scripts/magnet.py cost) so")
        w("   the next report can forecast from measurements instead of assumptions.")
    if verdict.get("measured_s") is not None:
        w(f"   this run: {done_calls} call(s) completed; the last took {human_time(verdict['measured_s'])}")
    if not run_pts:
        w("")

    # ---------------------------------------------------------------------------------------------
    w("5. WHAT THIS COMPUTER CAN'T DO")
    w(rule)
    sizes = sorted({max(4, n - 6), n - 4, n - 2, n, n + 2, n + 4, limits.max_wires_by_memory(), limits.max_wires_by_memory() + 1,
                    *(pt["wires"] for pt in run_pts)})
    rows = hardware.capacity(prof, limits.mem_budget_bytes, sizes=sizes)
    ram = prof.get("memory_bytes") or 1
    mod = verdict.get("_mod")
    w(f"   {'qubits':>6}  {'memory':>9}  {'time per call':>14}  {'best possible':>13}  {'share of RAM':<22}  verdict")
    for row in rows:
        k = row["qubits"]
        res_k = resources(mod, {**job.options, "n": k}, verdict["call"]["args"]) if mod is not None and "n" in job.options else None
        t_k = None
        measured = next((pt for pt in run_pts if pt["wires"] == k), None)
        if measured:
            t_k = measured["steady_s"]
        elif res_k and spg:
            t_k = spg * factor ** (k - k0) * res_k["gates"]
        problems = []
        if limits.max_wires is not None and k > limits.max_wires:
            problems.append("over the qubit cap")
        if not row["fits_budget"]:
            problems.append("over the memory budget" if row["fits_ram"] else "more than this computer's RAM")
        if t_k is not None and t_k > limits.max_call_s:
            problems.append(f"too slow (limit {limits.max_call_s:g} s)")
        verdict_txt = ", ".join(problems) or "runs here"
        mark = "  ← you asked" if k == n else ""
        best = f"{human_time(row['min_gate_s'] * res_k['gates'])}" if res_k else "-"
        t_txt = ("" if measured else "~") + human_time(t_k) if t_k else "-"
        mark = ("  ← measured in this run" if measured else "") + mark
        w(f"   {k:>6}  {human_bytes(row['need_bytes']):>9}  {t_txt:>14}  {best:>13}  "
          f"{_bar(row['need_bytes'], ram, width=20):<22}  {verdict_txt}{mark}")
    asked = next((r for r in rows if r["qubits"] == n), None)
    res_n = res
    if asked and res_n and asked["min_gate_s"] * res_n["gates"] > limits.max_call_s:
        w(f"   → even a perfect simulator on this computer would need {human_time(asked['min_gate_s'] * res_n['gates'])} per call"
          f" at {n} qubits: no software trick fits it in {limits.max_call_s:g} s here.")
    for ln in _wrap(f"time per call = measured in this run, or ~extrapolated from it ({basis_how}). best possible = every "
                    f"gate streaming the whole state at the measured {prof.get('memory_bandwidth_gbs')} GB/s: a floor no "
                    "state-vector simulator on this computer can beat."):
        w(ln)
    w("   bigger classical machines only buy a few qubits each, because every qubit doubles the memory:")
    for k, v in cf["largest_on"].items():
        w(f"     {k:<34} {v} qubits")
    w("")

    # ---------------------------------------------------------------------------------------------
    w(f"6. WHAT A QUANTUM COMPUTER WOULD NEED (theoretical)")
    w(rule)
    w(f"   qubits        {n} logical qubits: one per spin. A quantum computer doesn't store the 2^{n} numbers;")
    w("                 its qubits ARE the state, so one more qubit is one more qubit, not double the memory.")
    if "gates" in qf:
        nz = qf["noisy"]
        ft = qf["fault_tolerant"]
        fid = nz["circuit_fidelity"]
        grade = ("usable as is" if fid > 0.5 else "degraded: needs error mitigation" if fid > 0.1
                 else "too noisy without error correction")
        w(f"   circuit       {qf['gates']:,} gates, {qf['two_qubit_gates']:,} of them two-qubit, {qf['depth']:,} layers deep")
        w(f"   shots         {qf['shots']:,}: a quantum computer gives one random outcome per run, so you repeat it")
        w(f"                 to average (±{q['precision']} needs 1/{q['precision']}² runs)")
        w(f"   today's noisy hardware")
        w(f"                 every gate has a small chance of error ({q['error_2q']:g} per two-qubit gate). Chance the whole")
        w(f"                 circuit runs error-free: ~{fid:.2g} → {grade}")
        w(f"                 time: {human_time(nz['time_per_shot_s'])} per shot, {human_time(nz['total_time_s'])} for all shots (gate time only)")
        w(f"   error-corrected hardware")
        w(f"                 each logical qubit is spread over many physical qubits (surface code, distance "
          f"{ft['code_distance']}),")
        w(f"                 chosen so the whole run fails less than {q['target_failure']:.0%} of the time:")
        w(f"                 ~{ft['physical_qubits']:,} physical qubits, {human_time(ft['time_per_shot_s'])} per shot, "
          f"{human_time(ft['total_time_s'])} for all shots")
        w(f"                 ({ft['note']})")
        w(f"   assumed       two-qubit gate {q['gate_time_2q_s'] * 1e9:g} ns, error {q['error_2q']:g}; one-qubit error "
          f"{q['error_1q']:g}; measurement {q['measure_time_s'] * 1e6:g} µs;")
        w(f"                 error-correction cycle {q['code_cycle_s'] * 1e6:g} µs; threshold {q['surface_code_threshold']:g} "
          "(edit QPU in app/limits.py)")
    else:
        w(f"   {qf['note']}: add one to the circuit file for gate, time and error-correction estimates")
    w("")

    # ---------------------------------------------------------------------------------------------
    w("7. HONEST CAVEATS")
    w(rule)
    w("   - The quantum numbers are order-of-magnitude estimates from the assumptions above, not a benchmark")
    w("     of any real machine.")
    w("   - Some problems have classical shortcuts. The 1D Ising ring is exactly solvable (free fermions), so")
    w("     other classical methods handle it at any size; the wall above applies to brute-force simulation")
    w("     of circuits without such structure (2D lattices, long-time dynamics).")
    w("")
    w("8. WHAT YOU CAN DO NEXT")
    w(rule)
    w(f"   - smaller:  pennypound {job.circuit_path.relative_to(ROOT) if job.circuit_path.is_relative_to(ROOT) else job.circuit_path} "
      f"{' '.join(json.dumps(a) for a in verdict['call']['args'])} -o n={max(4, (top['wires'] if top else n - 4))}")
    w("   - anyway:   raise the limits if the machine allows, e.g. --max-call-s 3600 --mem-budget-gb 24 --max-wires 30")
    w("   - measure:  .venv/bin/python scripts/magnet.py cost   (more sizes → better forecasts)")
    w("   - explore:  pennypound tui  (F4: this computer's capacity, live)")
    w("")
    w("GLOSSARY")
    w(rule)
    w("   qubit          the quantum version of a bit; here, one spin of the magnet")
    w("   state vector   the 2^n numbers a normal computer needs to describe n linked qubits exactly")
    w("   gate           one step of the circuit acting on one or two qubits")
    w("   depth          how many layers of gates must run one after another")
    w("   shot           one run of the circuit on a quantum computer, giving one random outcome")
    w("   fidelity       the chance the circuit ran without any error")
    w("   logical qubit  an error-corrected qubit built from many physical qubits")
    w("   surface code   the standard error-correcting code; distance d tolerates about d/2 errors")
    text = "\n".join(L) + "\n"

    data = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "circuit": str(job.circuit_path), "name": job.name, "qubits": n,
            "call": verdict["call"], "options": job.options, "stage": verdict["stage"], "reasons": verdict["reasons"],
            "limits": limits.describe(), "hardware": {k: v for k, v in prof.items() if not k.startswith("_")},
            "live": live, "history": hist, "scaling": {"factor": factor, "how": verdict["factor_how"]},
            "classical_forecast": cf, "quantum_forecast": qf, "completed_calls": done_calls,
            "measured_in_run": run_pts, "basis": basis_how, "growth_per_qubit": factor,
            "parameters": [{"name": a, "value": v, "meaning": m} for a, v, m in explain_call(verdict.get("_mod"), job.options, verdict["call"]["args"])],
            "constraints": constraint_rows(n, cf.get("time_per_call_s"), "", limits)}
    paths = []
    if os.environ.get("PP_REPORT_LATEST", "1").lower() not in ("0", "false", "no"):
        # real runs: the latest copy in results/, and a permanent one in results/quantum-required/
        paths += [ROOT / "results" / "QUANTUM-REQUIRED.txt",
                  ROOT / "results" / "quantum-required" / f"{time.strftime('%Y%m%d-%H%M%S')}-{job.name}.txt"]
    if run_dir:
        paths.append(run_dir / "QUANTUM-REQUIRED.txt")
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.with_suffix(".json").write_text(json.dumps(data, indent=2, default=str))
    log.warning("QUANTUM REQUIRED: classical limit reached", wires=n, reason=verdict["reasons"][0],
                report=str(paths[-1]))
    return paths[-1]


def estimate(job, mod, limits: Limits) -> dict:
    """What a run of this job would need here, and whether the guard would stop it (no run, no report)."""
    from . import hardware

    n = job.placement.get("wires") or 0
    prof = hardware.profile()
    hist = history(job.circuit_path, mod)
    factor, how = scaling(hist)
    res = resources(mod, job.options, job.calls[0]["args"]) if job.calls else None
    cf = classical_forecast(n, res, hist, factor)
    bw = (prof.get("memory_bandwidth_gbs") or 50) * 1e9
    verdict = preflight(job, mod, limits)
    return {"qubits": n, "device": job.placement.get("device"), "memory_bytes": state_bytes(n),
            "budget_bytes": limits.mem_budget_bytes, "max_wires": limits.max_wires, "max_call_s": limits.max_call_s,
            "time_per_call_s": cf.get("time_per_call_s"), "gates": (res or {}).get("gates"),
            "best_possible_s": (2 * 2**n * BYTES_PER_AMPLITUDE / bw * res["gates"]) if res else None,
            "largest_measured": hist[-1]["wires"] if hist else None, "scaling": factor, "scaling_how": how,
            "quantum_required": bool(verdict), "reasons": verdict["reasons"] if verdict else [],
            "quantum": quantum_forecast(n, res)}
