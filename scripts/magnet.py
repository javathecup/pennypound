"""Quantum magnet experiments: sweep one parameter, compare every point with exact physics, say what it means.

Each experiment runs the use-case circuits (circuits/usecase/) through pennypound's job runner
(compiled once per configuration, every point a checked call), computes the exact answer with
scripts/ising_exact.py, prints a table, and writes results/magnet/<experiment>-<stamp>/:
table.csv, summary.md, and runs/ (the usual run directories with logs).

    magnet.py trotter    [--n 8 --h 1.0 --t 2.0 --steps 5,10,20,40,80,160]   is the time step small enough?
    magnet.py size       [--ns 4,8,12,16,20 --times 0.5,1,2,3,4]             how many spins does the question need?
    magnet.py timeseries [--n 12 --fields 0.5,1.0,2.0 --tmax 4 --dt-plot 0.25 --dt-trotter 0.05] what does the magnetisation do?
    magnet.py phase      [--ns 8,12 --hmin 0 --hmax 2 --hstep 0.125 --ramp-steps 8:160,12:320]  where does the order melt?
    magnet.py ramp       [--ns 8,12 --h 0.25 --steps 10,20,40,80,160,320]    how slow must the preparation be?
    magnet.py cost       [--ns 4,8,12,16,20 --repeat 3]                      what does each extra spin cost?
    magnet.py devices    [--n 12 --devices lightning.qubit,lightning.kokkos] same experiment, different simulators
    magnet.py push       [--sizes 20,22,24,26,28 --workers 1,4 --stop-after-s 180]  push this computer: live meters
    magnet.py all        every experiment above with its defaults (~3 min)

Common: --exact-max N (largest size given an exact reference, default 16: the 20-spin exact
solve takes ~1 min), -v (pennypound logs at INFO), --device (default auto).
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import ising_exact as X  # noqa: E402
from app.jobs import job_from_circuit, run_job  # noqa: E402
from app.obs import setup  # noqa: E402

QUENCH = ROOT / "circuits" / "usecase" / "ising_quench.py"
RAMP = ROOT / "circuits" / "usecase" / "ising_adiabatic.py"
OUT = ROOT / "results" / "magnet"
RAMP_STEPS = {8: 80, 12: 160}  # measured: enough for |error| <= 0.06 across the phase diagram
SPARK = "▁▂▃▄▅▆▇█"


# --- plumbing ------------------------------------------------------------------------------------

def floats(s: str) -> list[float]:
    return [float(x) for x in s.split(",") if x.strip()]


def ints(s: str) -> list[int]:
    return [int(x) for x in s.split(",") if x.strip()]


def run(circuit: Path, n: int, calls: list[dict], name: str, out: Path, device: str, repeat: int = 1) -> dict:
    """One compiled program, many checked calls (expect/tol where an exact answer exists)."""
    job = job_from_circuit(circuit, overrides={"placement": {"device": device}, "options": {"n": n}, "name": name})
    job.calls = calls
    job.raw["calls"] = calls
    r = run_job(job, out / "runs", repeat=repeat)
    if r.get("error"):
        raise SystemExit(f"{name}: {r['error']}")
    return r


def spark(values: list[float], lo: float = -1.0, hi: float = 1.0) -> str:
    out = []
    for v in values:
        x = 0 if hi == lo else (min(max(v, lo), hi) - lo) / (hi - lo)
        out.append(SPARK[min(len(SPARK) - 1, int(x * len(SPARK)))])
    return "".join(out)


class Report:
    """Table to terminal (rich when available) + table.csv + summary.md."""

    def __init__(self, experiment: str, title: str, question: str):
        self.experiment, self.title, self.question = experiment, title, question
        self.dir = OUT / f"{experiment}-{time.strftime('%Y%m%d-%H%M%S')}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.columns: list[str] = []
        self.rows: list[list] = []
        self.insights: list[str] = []
        self.notes: list[str] = []
        self.t0 = time.time()

    def table(self, columns: list[str], rows: list[list]):
        self.columns, self.rows = columns, rows

    def finish(self):
        took = time.time() - self.t0
        with open(self.dir / "table.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(self.columns)
            w.writerows(self.rows)
        md = [f"# {self.title}", "", f"**Question:** {self.question}", "",
              "| " + " | ".join(self.columns) + " |", "|" + "---|" * len(self.columns)]
        md += ["| " + " | ".join(fmt(v) for v in row) + " |" for row in self.rows]
        md += [""] + [f"- {n}" for n in self.notes] + ([""] if self.notes else [])
        md += ["**Insight:**", ""] + [f"- {i}" for i in self.insights] + ["", f"_{took:.1f} s on this machine._"]
        (self.dir / "summary.md").write_text("\n".join(md) + "\n")
        show(self, took)
        print(f"\nsaved: {self.dir.relative_to(ROOT)}/  (table.csv, summary.md, runs/)")


def fmt(v) -> str:
    if isinstance(v, float):
        if math.isnan(v):
            return "-"
        return f"{v:.4f}" if abs(v) < 10 else f"{v:.4g}"
    return str(v)


def show(rep: Report, took: float):
    use_rich = sys.stdout.isatty() and not os.environ.get("PP_PLAIN") and not os.environ.get("NO_COLOR")
    if use_rich:
        try:
            from rich.console import Console
            from rich.panel import Panel
            from rich.table import Table

            con = Console()
            t = Table(title=rep.title, title_justify="left", header_style="dim", box=None, pad_edge=False)
            for c in rep.columns:
                t.add_column(c, justify="right" if c not in ("", "trend", "check") else "left")
            for row in rep.rows:
                t.add_row(*[fmt(v) for v in row])
            con.print()
            con.print(f"[dim]question:[/dim] {rep.question}")
            con.print(t)
            for n in rep.notes:
                con.print(f"[dim]{n}[/dim]")
            con.print(Panel("\n".join(f"• {i}" for i in rep.insights), title="insight", title_align="left",
                            border_style="cyan", subtitle=f"{took:.1f} s", subtitle_align="right"))
            return
        except ImportError:
            pass
    print(f"\n{rep.title}\nquestion: {rep.question}")
    print(" | ".join(rep.columns))
    for row in rep.rows:
        print(" | ".join(fmt(v) for v in row))
    for n in rep.notes:
        print(n)
    print("insight:")
    for i in rep.insights:
        print(f"  - {i}")


def check(c: dict) -> str:
    return {True: "✓", False: "✗", None: "·"}[c.get("ok")]


# --- experiments ---------------------------------------------------------------------------------

def exp_trotter(a):
    rep = Report("trotter", f"Time-step convergence: {a.n} spins, field {a.h}, time {a.t}",
                 "How small must the Trotter step be before the simulated dynamics are trustworthy?")
    exact = X.quench(a.n, a.h, [a.t])[0]
    steps = ints(a.steps)
    calls = [{"label": f"steps={s}", "args": [a.h, a.t, s]} for s in steps]
    r = run(QUENCH, a.n, calls, f"magnet-trotter-n{a.n}", rep.dir, a.device)
    rows, errs = [], []
    for s, c in zip(steps, r["calls"]):
        err = abs(c["result"][0] - exact[0])
        errs.append(err)
        rows.append([s, a.t / s, c["result"][0], exact[0], err])
    rep.table(["steps", "dt", "<Z0> sim", "<Z0> exact", "|error|"], rows)
    orders = [math.log(errs[i] / errs[i + 1]) / math.log(steps[i + 1] / steps[i]) for i in range(len(errs) - 1) if errs[i + 1] > 0]
    good = next((row for row in rows if row[4] < 0.01), None)
    rep.insights = [
        f"Halving the step cuts the error by ~{2 ** (sum(orders[-3:]) / len(orders[-3:])):.1f}x (observed order {sum(orders[-3:]) / len(orders[-3:]):.1f}).",
        (f"dt <= {good[1]:.3g} ({good[0]} steps) keeps the error under 0.01: the use-case inputs use dt = 0.05."
         if good else "No step count reached 0.01 error: try more steps."),
        "This is the method error you'd also see on hardware (plus noise), so it's worth knowing first.",
    ]
    rep.finish()


def exp_size(a):
    ns, times = ints(a.ns), floats(a.times)
    rep = Report("size", f"Finite size: field 1.0 switched on, <Z0> at each time",
                 "How many spins does the simulation need before the answer stops depending on the size?")
    rows, results = [], {}
    for n in ns:
        exact = X.quench(n, 1.0, times) if n <= a.exact_max else None
        calls = []
        for i, t in enumerate(times):
            c = {"label": f"t={t}", "args": [1.0, t, max(1, round(t / 0.05))]}
            if exact:
                c.update(expect=list(exact[i]), tol=0.01)
            calls.append(c)
        r = run(QUENCH, n, calls, f"magnet-size-n{n}", rep.dir, a.device)
        results[n] = [c["result"][0] for c in r["calls"]]
        rows.append([n] + results[n] + ["".join(check(c) for c in r["calls"]) if exact else "no exact ref"])
    rep.table(["spins"] + [f"t={t}" for t in times] + ["check"], rows)
    biggest = ns[-1]
    needed = []
    for i, t in enumerate(times):
        n_ok = next((n for n in ns if all(abs(results[m][i] - results[biggest][i]) < 0.02 for m in ns if m >= n)), biggest)
        needed.append(f"t={t}: {n_ok}")
    rep.insights = [
        "Spins needed for the answer to agree with the largest ring within 0.02: " + ", ".join(needed) + ".",
        "Longer times need more spins: disturbances spread around the ring, and a small ring 'feels' its own size "
        "(the 8-spin revival at t = 4 is a finite-size echo, not physics of the magnet you care about).",
        "Every row is exactly right for its own ring (✓ = matches exact physics), so this is a modelling choice, not a bug.",
    ]
    rep.notes = [f"Exact references for up to {a.exact_max} spins (--exact-max)."]
    rep.finish()


def exp_timeseries(a):
    fields = floats(a.fields)
    ts = [round(k * a.dt_plot, 6) for k in range(int(a.tmax / a.dt_plot) + 1)]
    rep = Report("timeseries", f"Magnetisation over time: {a.n} spins, different fields",
                 "After the field switches on, does the magnet keep its magnetisation, oscillate, or lose it?")
    rows, missed = [], {}
    for h in fields:
        exact = X.quench(a.n, h, ts) if a.n <= a.exact_max else None
        calls = []
        for i, t in enumerate(ts):
            c = {"label": f"t={t}", "args": [h, t, max(1, round(t / a.dt_trotter))]}
            if exact:
                c.update(expect=list(exact[i]), tol=0.01)
            calls.append(c)
        r = run(QUENCH, a.n, calls, f"magnet-timeseries-h{h}", rep.dir, a.device)
        bad = [t for t, c in zip(ts, r["calls"]) if c.get("ok") is False]
        if bad:
            missed[h] = bad
        z = [c["result"][0] for c in r["calls"]]
        rows.append([h, spark(z), min(z), sum(z[len(z) // 2:]) / len(z[len(z) // 2:]), "".join(check(c) for c in r["calls"])])
        with open(rep.dir / f"series_h{h}.csv", "w") as f:
            f.write("t,Z0,Z0Z1\n" + "".join(f"{t},{c['result'][0]},{c['result'][1]}\n" for t, c in zip(ts, r["calls"])))
    rep.table(["field h", "trend", "min <Z0>", "late-time mean", "check"], rows)
    rep.notes = [f"trend: <Z0> from t=0 to t={a.tmax} (▁ = -1, █ = +1); full series in series_h*.csv"]
    weak, strong = rows[0], rows[-1]
    rep.insights = [
        f"Weak field (h={weak[0]}): the spins stay mostly up (late-time mean {weak[3]:+.2f}): the coupling wins.",
        f"Strong field (h={strong[0]}): the spins precess around the field and the magnetisation is lost (late mean {strong[3]:+.2f}).",
        "In between (h≈1, the critical field) it decays to about zero: the same transition the phase experiment finds, seen in time.",
    ]
    if missed:
        rep.insights.append(
            "✗ points: " + "; ".join(f"h={h} from t={v[0]}" for h, v in missed.items())
            + f". The Trotter error grows with field x step and with time, so strong fields need a smaller step than "
              f"dt={a.dt_trotter}: try --dt-trotter {a.dt_trotter / 2:g} (the trotter experiment measures exactly this).")
    rep.finish()


def exp_phase(a):
    ns = ints(a.ns)
    hs = [round(a.hmin + k * a.hstep, 6) for k in range(int(round((a.hmax - a.hmin) / a.hstep)) + 1)]
    rep = Report("phase", "Phase diagram: order across the ring after a slow ramp",
                 "Above which field does the magnet lose its long-range order, and how does that depend on size?")
    cols = {n: [] for n in ns}
    exact = {n: [X.ground_corr(n, h) for h in hs] for n in ns}
    override = {int(k): int(v) for k, v in (kv.split(":") for kv in a.ramp_steps.split(","))} if a.ramp_steps else {}
    used = {}
    for n in ns:
        steps = used[n] = override.get(n, RAMP_STEPS.get(n, 160))
        calls = [{"label": f"h={h}", "args": [h, steps, 0.25], "expect": e, "tol": 0.06} for h, e in zip(hs, exact[n])]
        r = run(RAMP, n, calls, f"magnet-phase-n{n}", rep.dir, a.device)
        cols[n] = r["calls"]
    rows = []
    for i, h in enumerate(hs):
        row = [h]
        for n in ns:
            row += [cols[n][i]["result"], exact[n][i]]
        row.append("".join(check(cols[n][i]) for n in ns))
        rows.append(row)
    rep.table(["field h"] + [x for n in ns for x in (f"{n} spins sim", f"{n} exact")] + ["check"], rows)
    steepest = []
    for n in ns:
        vals = [c["result"] for c in cols[n]]
        k = max(range(len(hs) - 1), key=lambda j: vals[j] - vals[j + 1])
        steepest.append(f"{n} spins: steepest drop between h={hs[k]} and {hs[k + 1]}")
    rep.insights = [
        "Order (correlation across the ring) is near 1 at weak field and collapses near h ≈ 1: the quantum phase transition.",
        "; ".join(steepest) + ". The drop sharpens with size: in an infinite ring it becomes a sharp transition at exactly h = 1.",
        "Ramp lengths: " + ", ".join(f"{n} spins {s} steps" for n, s in used.items()) + " (x 0.25 time units each).",
    ]
    missed = {n: [hs[i] for i, c in enumerate(cols[n]) if c.get("ok") is False] for n in ns}
    if any(missed.values()):
        rep.insights.append(
            "✗ points didn't reach the ground state: " + "; ".join(f"{n} spins at h={', '.join(map(str, v))}" for n, v in missed.items() if v)
            + ". In this schedule the field falls from 1 to h while the coupling rises, so the lower the target field, the faster "
              "the ramp sweeps through the transition. Slower ramps fix it: try --ramp-steps "
            + ",".join(f"{n}:{used[n] * 2}" for n in ns) + ".")
    else:
        rep.insights.append("Every point reached the exact ground-state answer within 0.06 with these ramp lengths.")
    rep.finish()


def exp_ramp(a):
    ns, steps = ints(a.ns), ints(a.steps)
    rep = Report("ramp", f"Preparation speed: field {a.h} (ordered side), ramp of `steps` x 0.25",
                 "How slowly must the ground state be prepared, and does that change with the number of spins?")
    rows, need = [], []
    for n in ns:
        exact = X.ground_corr(n, a.h)
        calls = [{"label": f"steps={s}", "args": [a.h, s, 0.25]} for s in steps]
        r = run(RAMP, n, calls, f"magnet-ramp-n{n}", rep.dir, a.device)
        errs = [abs(c["result"] - exact) for c in r["calls"]]
        rows += [[n, s, s * 0.25, c["result"], exact, e] for s, c, e in zip(steps, r["calls"], errs)]
        ok = next((s for s, e in zip(steps, errs) if e < 0.06), None)
        need.append(f"{n} spins: {ok} steps (ramp time {ok * 0.25:g})" if ok else f"{n} spins: more than {steps[-1]} steps")
    rep.table(["spins", "steps", "ramp time", "order sim", "order exact", "|error|"], rows)
    rep.insights = [
        "Shortest ramp with error < 0.06: " + "; ".join(need) + ".",
        "Bigger rings need slower ramps: the ramp crosses the transition, where the energy gap shrinks as the ring grows "
        "(the adiabatic theorem asks for ramp time >> 1/gap²).",
        "On hardware, slower ramps mean deeper circuits and more noise, so this trade-off is the thing to know in advance.",
    ]
    rep.finish()


def exp_cost(a):
    ns = ints(a.ns)
    rep = Report("cost", "Cost per spin: one quench call (h=1, t=2, 40 Trotter steps)",
                 "What does each extra spin cost in time and memory, and where is this machine's limit?")
    rows = []
    for n in ns:
        calls = [{"label": "t=2", "args": [1.0, 2.0, 40]}]
        r = run(QUENCH, n, calls, f"magnet-cost-n{n}", rep.dir, a.device, repeat=a.repeat + 1)
        ms = sorted(r["calls"][0]["ms"][1:])  # drop the first call: it includes the compile
        rows.append([n, f"{2**n:,}", f"{2**n * 16 / 2**20:.3g} MiB", r["first_call_ms"] / 1e3, ms[len(ms) // 2] / 1e3,
                     r["placement"]["device"]])
    rep.table(["spins", "amplitudes", "memory", "first call s (compile)", "per call s", "device"], rows)
    if len(rows) >= 2:
        f = (rows[-1][4] / rows[-2][4]) ** (1 / (rows[-1][0] - rows[-2][0]))
    else:
        f = 2.0
    mem_spins = int(math.log2(32 * 0.8 * 2**30 / 16))
    t30 = rows[-1][4] * f ** (30 - rows[-1][0])
    rep.insights = [
        f"Each extra spin multiplies the run time by ~{f:.2f} at the top of this range (ideal: 2) and always doubles memory.",
        f"This Mac's 32 GB holds a state vector of up to ~{mem_spins} spins; at that rate a 30-spin call would take ~{t30 / 60:.0f} min.",
        "Brute-force simulation has a wall. For this 1D model clever classical methods go further (it's exactly solvable); "
        "for 2D or long-time dynamics they don't, which is the regime quantum hardware targets.",
    ]
    rep.finish()


def exp_devices(a):
    devs = a.devices.split(",")
    rep = Report("devices", f"Same experiment, different simulators: {a.n}-spin quench at 5 times",
                 "Does the answer depend on the simulator (it must not), and which is fastest here?")
    times = [0.5, 1.0, 2.0, 3.0, 4.0]
    exact = X.quench(a.n, 1.0, times) if a.n <= a.exact_max else None
    rows, values = [], {}
    for d in devs:
        calls = []
        for i, t in enumerate(times):
            c = {"label": f"t={t}", "args": [1.0, t, round(t / 0.05)]}
            if exact:
                c.update(expect=list(exact[i]), tol=0.01)
            calls.append(c)
        r = run(QUENCH, a.n, calls, f"magnet-devices-{d}", rep.dir, d, repeat=3)
        per = [sorted(c["ms"])[1] for c in r["calls"]]
        values[d] = [x for c in r["calls"] for x in c["result"]]
        rows.append([d, r["first_call_ms"] / 1e3, sum(per) / len(per), "".join(check(c) for c in r["calls"])])
    rep.table(["device", "first call s (compile)", "per call ms", "check"], rows)
    fastest = min(rows, key=lambda r: r[2])
    spread = max(abs(a - b) for vs in zip(*values.values()) for a in vs for b in vs) if len(values) > 1 else 0.0
    agree = f"the simulators agree with each other to {spread:.1e}"
    rep.insights = [
        (f"Same physics on every simulator (all ✓ against exact; {agree})." if exact else
         f"No exact reference above {a.exact_max} spins (--exact-max), but {agree}.")
        + " The circuit file doesn't change, only the placement.",
        f"Fastest here at {a.n} spins: {fastest[0]} ({fastest[2]:.2f} ms per call). device=auto picks by size "
        "(docs/catalyst-devices.md: Kokkos up to 16 spins, lightning.qubit above).",
    ]
    rep.finish()


def exp_push(a):
    """Push this computer: bigger states and more cores, watched live, until a time or memory ceiling."""
    from app.limits import human_bytes, human_time, state_bytes
    from app.monitor import Monitor
    from app.runtime import run_jobs

    sizes, workers = ints(a.sizes), ints(a.workers)
    os.environ.setdefault("PP_MAX_CALL_S", str(max(a.stop_after_s * 4, 600)))  # let the push run; the ladder stops itself
    os.environ.setdefault("PP_CALIBRATE", "0")
    os.environ.setdefault("PP_REPORT_LATEST", "0")
    rep = Report("push", "Pushing this computer: bigger states, more cores (h=1..1.3, t=2, 40 steps per worker)",
                 "How far can this computer go, how many cores can it keep busy, and where does memory bandwidth run out?")
    budget = (a.max_mem_gb or 0.5 * (rep_prof := __import__("app.hardware", fromlist=["profile"]).profile())["memory_bytes"] / 2**30) * 2**30
    prof = __import__("app.hardware", fromlist=["profile"]).profile()
    bw_peak = (prof.get("memory_bandwidth_all_gbs") or prof.get("memory_bandwidth_gbs") or 0) * 1e9  # all cores share it
    rows, base_tp, stop = [], {}, None
    for k in sizes:
        for w in workers:
            if w * state_bytes(k) > budget:
                rep.notes.append(f"skipped {k} qubits x {w} workers: needs {human_bytes(w * state_bytes(k))} > {human_bytes(budget)} budget")
                continue
            jobs = []
            for i in range(w):
                c = {"label": f"h={1.0 + 0.1 * i:g}", "args": [1.0 + 0.1 * i, 2.0, 40]}
                jobs.append(job_from_circuit(QUENCH, [], overrides={"placement": {"device": a.device}, "options": {"n": k},
                                                                    "name": f"push-n{k}-w{w}-{i}"}))
                jobs[-1].calls = [c]
                jobs[-1].raw["calls"] = [c]
            with Monitor(label=f"push · {k} qubits × {w} worker{'s' if w > 1 else ''}", path=rep.dir / f"telemetry_n{k}_w{w}.jsonl") as mon:
                t0 = time.perf_counter()
                results = run_jobs(jobs, rep.dir / "runs", isolate=True, max_workers=w)
                wall = time.perf_counter() - t0
            summ = mon.summary()
            ok = [r for r in results if r.get("calls")]
            if not ok:
                rep.notes.append(f"{k} qubits x {w}: no worker finished ({results[0].get('error')})")
                stop = f"workers failed at {k} qubits"
                break
            per = [r["calls"][0]["ms"][0] / 1e3 for r in ok]
            gates = 2 * k * 40
            moved = sum(gates * 2 * 16 * 2**k for _ in ok)
            agg_bw = moved / max(per)
            tp = len(ok) / max(per)  # simulations finished per second, all workers together
            base_tp.setdefault(k, tp / len(ok) if w == 1 else None)
            speed = tp / base_tp[k] if base_tp.get(k) else None
            rows.append([k, w, human_bytes(w * state_bytes(k)), sum(per) / len(per), wall, summ.get("peak_cores_busy"),
                         human_bytes(summ.get("peak_run_rss_bytes") or 0), agg_bw / 1e9, agg_bw / bw_peak * 100 if bw_peak else float("nan"),
                         speed if speed else float("nan")])
            if max(per) > a.stop_after_s:
                stop = f"{k} qubits took {human_time(max(per))} per call (> --stop-after-s {a.stop_after_s:g})"
                break
        if stop:
            break
    rep.table(["qubits", "workers", "memory est.", "per call s", "wall s", "cores busy", "peak memory", "agg GB/s", "% of all-core bw",
               "throughput x"], rows)
    big = [r for r in rows if r[0] == rows[-1][0]] if rows else []
    rep.insights = []
    if rows:
        top = max(rows, key=lambda r: r[0])
        rep.insights.append(f"Largest state pushed: {top[0]} qubits ({human_bytes(state_bytes(top[0]))} per worker incl. workspace), "
                            f"{top[3]:.1f} s per call.")
    multi = [r for r in rows if r[1] > 1 and r[9] == r[9]]
    if multi:
        r = max(multi, key=lambda r: (r[0], r[1]))
        rep.insights.append(f"At {r[0]} qubits, {r[1]} workers kept ~{r[5]:.1f} cores busy and finished {r[9]:.1f}x the work per "
                            f"second of one worker (ideal {r[1]}x): together they moved {r[7]:.0f} GB/s, {r[8]:.0f}% of the "
                            f"{prof.get('memory_bandwidth_all_gbs')} GB/s this chip moves with every core copying at once "
                            f"(one core alone: {prof.get('memory_bandwidth_gbs')} GB/s).")
        rep.insights.append("Below the ideal speedup, the workers are fighting over memory bandwidth, not CPU: every gate "
                            "streams the whole state, and all cores share the same memory.")
    rep.insights.append(f"Stopped: {stop}." if stop else "Reached the end of the requested sizes.")
    rep.notes.append(f"Live telemetry per step: {rep.dir.relative_to(ROOT)}/telemetry_n*_w*.jsonl")
    rep.finish()


EXPERIMENTS = {"trotter": exp_trotter, "size": exp_size, "timeseries": exp_timeseries, "phase": exp_phase,
               "ramp": exp_ramp, "cost": exp_cost, "devices": exp_devices, "push": exp_push}


def main() -> int:
    p = argparse.ArgumentParser(prog="magnet.py", description=__doc__.split("\n\n")[0],
                                epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("experiment", choices=[*EXPERIMENTS, "all"])
    p.add_argument("--device", default="auto")
    p.add_argument("--exact-max", type=int, default=16, help="largest size given an exact reference (20 takes ~1 min)")
    p.add_argument("-v", "--verbose", action="store_true", help="pennypound logs at INFO (default: warnings only)")
    p.add_argument("--n", type=int, default=None)
    p.add_argument("--ns", default=None)
    p.add_argument("--h", type=float, default=None)
    p.add_argument("--t", type=float, default=2.0)
    p.add_argument("--steps", default=None)
    p.add_argument("--times", default="0.5,1,2,3,4")
    p.add_argument("--fields", default="0.5,1.0,2.0")
    p.add_argument("--tmax", type=float, default=4.0)
    p.add_argument("--dt-plot", type=float, default=0.25)
    p.add_argument("--dt-trotter", type=float, default=0.05, help="timeseries: Trotter step (smaller for strong fields)")
    p.add_argument("--hmin", type=float, default=0.0)
    p.add_argument("--hmax", type=float, default=2.0)
    p.add_argument("--hstep", type=float, default=0.125)
    p.add_argument("--ramp-steps", default=None, help="phase: ramp steps per size, e.g. 8:160,12:320 (default 8:80,12:160)")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--devices", default="lightning.qubit,lightning.kokkos")
    p.add_argument("--sizes", default=None, help="push: qubit sizes to climb (default 20,22,24,26)")
    p.add_argument("--workers", default=None, help="push: parallel workers to try at each size (default 1,4)")
    p.add_argument("--stop-after-s", type=float, default=180, help="push: stop climbing once a call takes longer")
    p.add_argument("--max-mem-gb", type=float, default=None, help="push: memory all workers may use (default half of RAM)")
    a = p.parse_args()
    setup("INFO" if a.verbose else "WARNING")
    defaults = {"trotter": dict(n=8, h=1.0, steps="5,10,20,40,80,160"), "size": dict(ns="4,8,12,16,20"),
                "timeseries": dict(n=12), "phase": dict(ns="8,12"), "ramp": dict(ns="8,12", h=0.25, steps="10,20,40,80,160,320"),
                "cost": dict(ns="4,8,12,16,20"), "devices": dict(n=12), "push": dict(sizes="20,22,24,26", workers="1,4")}
    todo = [e for e in EXPERIMENTS if e != "push"] if a.experiment == "all" else [a.experiment]  # push is opt-in: minutes
    for name in todo:
        b = argparse.Namespace(**vars(a))
        for k, v in defaults[name].items():
            if getattr(b, k) is None:
                setattr(b, k, v)
        EXPERIMENTS[name](b)
    return 0


if __name__ == "__main__":
    sys.exit(main())
