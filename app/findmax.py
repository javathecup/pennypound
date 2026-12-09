"""Find the most spins (qubits) this computer can simulate before it hits its performance threshold.

The size isn't chosen by you: the climb adds one spin at a time and, at every step, asks the
hardware. Before running size n it checks:

    memory budget   state(n) = 2^n x 16 B x 2 workspace (x workers) <= budget       (RAM: default half)
    free memory     state(n) <= memory free on the system right now, minus 1 GiB    (live: other apps count)
    forecast        time(n) predicted from this climb's last two measurements <= threshold

and after running it:

    measured time   the call's measured time <= threshold
    efficiency      bandwidth achieved / this chip's measured peak >= floor (default 20%):
                    a collapse means the machine started swapping or thrashing, i.e. past its
                    real capacity even if the clock hasn't run out yet

The first failing condition ends the climb. The answer is the last size that passed every condition,
together with the condition that stopped it (values and verdicts), the headroom to the next size,
and the full climb table. Results: results/magnet/findmax-<stamp>/ (MAX-SPINS.txt, climb.json, runs/,
telemetry) and results/capacity.json (read by the TUI and `pennypound capacity`).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .obs import get

log = get("findmax")

ROOT = Path(__file__).resolve().parent.parent
CAPACITY = ROOT / "results" / "capacity.json"


def find_max(circuit: Path, args: list, *, threshold_s: float = 30.0, mem_budget_bytes: float | None = None,
             start: int = 10, workers: int = 1, min_efficiency: float = 0.20, max_n: int = 40,
             device: str = "auto", out: Path | None = None, live: bool | None = None) -> dict[str, Any]:
    from . import hardware
    from .jobs import job_from_circuit, load_circuit, run_job
    from .limits import human_bytes, human_time, resources, state_bytes
    from .monitor import Monitor
    from .runtime import run_jobs

    prof = hardware.profile()
    ram = prof.get("memory_bytes") or 0
    budget = mem_budget_bytes or 0.5 * ram
    peak_bw = ((prof.get("memory_bandwidth_all_gbs") if workers > 1 else prof.get("memory_bandwidth_gbs")) or 50) * 1e9
    mod = load_circuit(circuit)
    out = out or ROOT / "results" / "magnet" / f"findmax-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    # this routine owns the thresholds; keep the guard and its reports out of the way
    saved_env = {k: os.environ.get(k) for k in ("PP_MAX_CALL_S", "PP_MEM_BUDGET_GB", "PP_CALIBRATE", "PP_REPORT_LATEST")}
    os.environ.update(PP_MAX_CALL_S=str(max(threshold_s * 10, 3600)), PP_MEM_BUDGET_GB=str(budget / 2**30),
                      PP_CALIBRATE="0", PP_REPORT_LATEST="0")

    steps: list[dict] = []
    stop: dict | None = None
    log.info("climbing", circuit=circuit.name, args=json.dumps(args), threshold_s=threshold_s, workers=workers,
             budget=human_bytes(budget), efficiency_floor=f"{min_efficiency:.0%}")
    try:
        for n in range(start, max_n + 1):
            res = resources(mod, {"n": n}, args) or {}
            gates = res.get("gates")
            need = state_bytes(n) * workers
            free = max(0.0, ram - (hardware.live().get("memory_used_bytes") or 0) - 2**30)
            measured = [s for s in steps if s.get("seconds")]
            forecast = None
            if len(measured) >= 2 and gates:
                a, b = measured[-2], measured[-1]
                growth = (b["s_per_gate"] / a["s_per_gate"]) ** (1 / (b["n"] - a["n"]))
                forecast = b["s_per_gate"] * growth ** (n - b["n"]) * gates
            checks = [
                {"name": "memory budget", "value": human_bytes(need), "limit": human_bytes(budget),
                 "condition": f"{human_bytes(need)} ≤ {human_bytes(budget)}", "ok": need <= budget, "when": "before"},
                {"name": "free memory", "value": human_bytes(need), "limit": human_bytes(free),
                 "condition": f"{human_bytes(need)} ≤ {human_bytes(free)} free now", "ok": need <= free, "when": "before"},
                {"name": "forecast time", "value": human_time(forecast) if forecast else "-", "limit": f"{threshold_s:g} s",
                 "condition": f"{human_time(forecast)} ≤ {threshold_s:g} s" if forecast else "not enough measurements yet",
                 "ok": forecast is None or forecast <= threshold_s, "when": "before"},
            ]
            step = {"n": n, "workers": workers, "need_bytes": need, "free_bytes": free, "gates": gates,
                    "forecast_s": forecast, "checks": checks}
            failed = next((c for c in checks if not c["ok"]), None)
            if failed:
                step["ran"] = False
                steps.append(step)
                stop = {"n": n, "check": failed, "stage": "before running"}
                log.info(f"stop before {n} spins: {failed['name']}", condition=failed["condition"])
                break

            # run it: one call per worker, the same arguments (different field per worker when parallel)
            repeat = 2 if (forecast or 0) < 5 else 1
            jobs = []
            for i in range(workers):
                call_args = [args[0] + 0.1 * i, *args[1:]] if workers > 1 else list(args)
                j = job_from_circuit(circuit, call_args, overrides={"placement": {"device": device}, "options": {"n": n},
                                                                    "name": f"findmax-n{n}" + (f"-w{i}" if workers > 1 else "")})
                jobs.append(j)
            with Monitor(label=f"findmax · {n} spins" + (f" × {workers} workers" if workers > 1 else "")
                               + f" · threshold {threshold_s:g} s", path=out / f"telemetry_n{n}.jsonl", live=live) as mon:
                if workers > 1:
                    results = run_jobs(jobs, out / "runs", isolate=True, max_workers=workers, repeat=repeat)
                else:
                    results = [run_job(jobs[0], out / "runs", repeat=repeat)]
            summ = mon.summary()
            done = [r for r in results if r.get("calls")]
            if len(done) < len(jobs):
                stop = {"n": n, "check": {"name": "run failed", "condition": results[0].get("error") or "a worker failed",
                                          "ok": False}, "stage": "while running"}
                step.update(ran=True, failed=True)
                steps.append(step)
                break
            secs = max(min(r["calls"][0]["ms"][1:] or r["calls"][0]["ms"]) / 1e3 for r in done)
            moved = (gates or 0) * 2 * 16 * 2**n * workers
            eff = (moved / secs) / peak_bw if moved and secs else None
            post = [
                {"name": "measured time", "value": human_time(secs), "limit": f"{threshold_s:g} s",
                 "condition": f"{human_time(secs)} ≤ {threshold_s:g} s", "ok": secs <= threshold_s, "when": "after"},
                {"name": "efficiency", "value": f"{eff:.0%}" if eff is not None else "-", "limit": f"{min_efficiency:.0%}",
                 "condition": f"{eff:.0%} of peak bandwidth ≥ {min_efficiency:.0%}" if eff is not None else "no gate count",
                 "ok": eff is None or n < 16 or eff >= min_efficiency, "when": "after"},
            ]
            step.update(ran=True, seconds=secs, s_per_gate=secs / gates if gates else None, bandwidth=moved / secs if secs else None,
                        efficiency=eff, peak_rss=summ.get("peak_run_rss_bytes"), cores=summ.get("peak_cores_busy"),
                        result=done[0]["calls"][0]["result"], checks=checks + post, run_dirs=[r.get("run_dir") for r in done])
            steps.append(step)
            log.info(f"{n} spins", time=human_time(secs), forecast=human_time(forecast) if forecast else "-",
                     bandwidth=f"{(moved / secs) / 1e9:.0f} GB/s" if secs else "-",
                     efficiency=f"{eff:.0%}" if eff is not None else "-", memory=human_bytes(summ.get("peak_run_rss_bytes") or 0))
            failed = next((c for c in post if not c["ok"]), None)
            if failed:
                stop = {"n": n, "check": failed, "stage": "after running"}
                log.info(f"stop at {n} spins: {failed['name']}", condition=failed["condition"])
                break
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    passed = [s for s in steps if s.get("ran") and all(c["ok"] for c in s["checks"])]
    best = passed[-1] if passed else None
    result = {"circuit": str(circuit), "args": args, "threshold_s": threshold_s, "workers": workers,
              "budget_bytes": budget, "min_efficiency": min_efficiency, "max_spins": best["n"] if best else None,
              "best": best, "stop": stop, "steps": steps, "hardware": {k: v for k, v in prof.items() if not k.startswith("_")},
              "when": time.strftime("%Y-%m-%d %H:%M:%S"), "out": str(out)}
    (out / "climb.json").write_text(json.dumps(result, indent=2, default=str))
    with open(out / "climb.csv", "w") as f:  # for charts (scripts/demo_magnet.py)
        f.write("spins,measured_s,forecast_s,bandwidth_gbs,efficiency,decision\n")
        for st in steps:
            bad = next((c for c in st["checks"] if not c["ok"]), None)
            f.write(f"{st['n']},{st.get('seconds') or ''},{st.get('forecast_s') or ''},"
                    f"{(st.get('bandwidth') or 0) / 1e9 or ''},{st.get('efficiency') or ''},"
                    f"{'fits' if st.get('ran') and not bad else (bad or {}).get('name', 'failed')}\n")
    (out / "MAX-SPINS.txt").write_text(render(result))
    _save_capacity(result)
    return result


def _save_capacity(result: dict) -> None:
    try:
        data = json.loads(CAPACITY.read_text()) if CAPACITY.is_file() else {}
    except ValueError:
        data = {}
    key = f"{Path(result['circuit']).name} {json.dumps(result['args'])} workers={result['workers']} threshold={result['threshold_s']:g}s"
    data[key] = {"circuit": Path(result["circuit"]).name, "args": result["args"], "workers": result["workers"],
                 "threshold_s": result["threshold_s"], "max_spins": result["max_spins"], "when": result["when"],
                 "stopped_by": (result["stop"] or {}).get("check", {}).get("name"), "report": str(Path(result["out"]) / "MAX-SPINS.txt")}
    CAPACITY.parent.mkdir(parents=True, exist_ok=True)
    CAPACITY.write_text(json.dumps(data, indent=2))


def lookup(circuit_name: str, workers: int = 1) -> list[dict]:
    """Saved answers for a circuit (newest first): used by the TUI and `pennypound capacity`."""
    try:
        data = json.loads(CAPACITY.read_text()) if CAPACITY.is_file() else {}
    except ValueError:
        return []
    rows = [v for v in data.values() if v["circuit"] == circuit_name and v["workers"] == workers]
    return sorted(rows, key=lambda v: v["when"], reverse=True)


def render(r: dict) -> str:
    from .limits import human_bytes, human_time

    hw = r["hardware"]
    L = []
    w = L.append
    rule = "─" * 96
    best, stop = r["best"], r["stop"]
    w("MAX SPINS ON THIS COMPUTER")
    w("═" * 96)
    w(f"{r['when']} · {hw.get('chip')} · {hw.get('p_cores')}P+{hw.get('e_cores')}E · {human_bytes(hw.get('memory_bytes') or 0)} · "
      f"{hw.get('memory_bandwidth_gbs')}/{hw.get('memory_bandwidth_all_gbs', '?')} GB/s (1 core/all)")
    w("")
    w("ANSWER")
    w(rule)
    if best:
        w(f"   This computer can simulate up to {best['n']} spins of {Path(r['circuit']).name} "
          f"(args {json.dumps(r['args'])}{', ' + str(r['workers']) + ' at once' if r['workers'] > 1 else ''})")
        w(f"   within the {r['threshold_s']:g} s performance threshold: {best['n']} spins took {human_time(best['seconds'])} per call,")
        w(f"   moved {best['bandwidth'] / 1e9:.0f} GB/s through memory ({best['efficiency']:.0%} of peak) and used "
          f"{human_bytes(best['peak_rss'] or 0)}.")
    else:
        w("   No size passed every condition.")
    if stop:
        c = stop["check"]
        w(f"   It stopped {stop['stage']} {stop['n']} spins because of: {c['name'].upper()}")
        w(f"     condition   {c['condition']}   →   false")
        nxt = next((s for s in r["steps"] if s["n"] == stop["n"]), {})
        if nxt.get("forecast_s"):
            w(f"     {stop['n']} spins would need ~{human_time(nxt['forecast_s'])} per call and {human_bytes(nxt['need_bytes'])} of memory")
    w("")
    w("HOW EACH STEP WAS DECIDED")
    w(rule)
    w("   before running: memory budget · free memory right now · forecast from this climb's last two sizes")
    w("   after running:  measured time · bandwidth efficiency (a collapse = swapping/thrashing)")
    w("")
    w(f"   {'spins':>5}  {'memory':>9}  {'forecast':>9}  {'measured':>9}  {'GB/s':>5}  {'eff':>4}  {'data in':>11}  {'cores':>5}  {'peak mem':>9}  decision")
    for s in r["steps"]:
        bad = next((c for c in s["checks"] if not c["ok"]), None)
        dec = "✓ fits" if s.get("ran") and not bad else f"✗ {bad['name']}" if bad else "✗ failed"
        if not s.get("ran"):
            dec += " (not run)"
        ran = s.get("seconds") is not None
        bw = f"{s['bandwidth'] / 1e9:.0f}" if ran and s.get("bandwidth") else "-"
        eff = f"{s['efficiency']:.0%}" if ran and s.get("efficiency") is not None else "-"
        cores = f"{s['cores']:.1f}" if ran and s.get("cores") is not None else "-"
        mem = human_bytes(s["peak_rss"]) if ran and s.get("peak_rss") else "-"
        fc = human_time(s["forecast_s"]) if s.get("forecast_s") else "-"
        took = human_time(s["seconds"]) if ran else "-"
        where = ("-" if not ran or s.get("efficiency") is None
                 else "cache" if s["efficiency"] > 1.0 else "main memory")
        w(f"   {s['n']:>5}  {human_bytes(s['need_bytes']):>9}  {fc:>9}  {took:>9}  {bw:>5}  {eff:>4}  {where:>11}  {cores:>5}  {mem:>9}  {dec}")
    ran_steps = [s for s in r["steps"] if s.get("efficiency") is not None]
    cached = [s for s in ran_steps if s["efficiency"] > 1.0]
    w("")
    w("   eff = bandwidth achieved / this computer's measured main-memory bandwidth"
      + (" (all cores, since several simulations shared it)." if r["workers"] > 1 else " (one core)."))
    if cached:
        cliff = next((s for s in ran_steps if s["efficiency"] <= 1.0 and s["n"] > cached[-1]["n"]), None)
        w(f"   Above 100% the state was small enough to stay in the chip's on-chip caches, which are faster than main")
        w(f"   memory (up to {cached[-1]['n']} spins here)." + (f" From {cliff['n']} spins it spilled into main memory and the rate fell to"
                                                                  f" {cliff['efficiency']:.0%}: the cache cliff." if cliff else ""))
    w("")
    w("THE CONDITIONS AT THE LAST STEP")
    w(rule)
    last = r["steps"][-1] if r["steps"] else None
    if last:
        for c in last["checks"]:
            w(f"   {'✓' if c['ok'] else '✗'} {c['name']:<14} {c['condition']:<44} ({c['when']} running)")
    w("")
    w("WHAT CHANGES THE ANSWER")
    w(rule)
    w(f"   --threshold-s   a longer acceptable wait buys about one spin per doubling (each spin ≈ ×2 time)")
    w(f"   --workers N     several simulations at once share memory bandwidth: fewer spins each")
    w(f"   --mem-budget-gb more memory only helps once time isn't the limit (each spin = ×2 memory)")
    w(f"   other apps      free memory is checked live: a busy machine can stop the climb earlier")
    return "\n".join(L) + "\n"
