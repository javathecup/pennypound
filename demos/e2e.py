#!/usr/bin/env python3
"""End-to-end check of the circuit -> compile -> simulate -> Backline setup, with parameter controls.

Stages (pick with --stages):
  A  circuit     resource counts for the encoded logical circuit
  B  control     compiled + simulated with NO decoding; X/Y/Z errors must break the stabilizers
                 (proves the check can fail, so C passing means something)
  C  backline    same circuit, syndromes decoded live by the coprocessor; every error must be fixed
  R  rtt         Backline transport round-trip latency with the echo coprocessor

Programs compile once per process; --runs repeats execution against the compiled programs.
Each run appends one JSON record to <out>/runs.jsonl. Exit code 0 = every run passed.

  ./e2e.py                                   # A,B,C,R once
  ./e2e.py --stages C --errors XZ --reps 50  # quick Backline check
  ./e2e.py --stages CR --runs 10             # repeated runs, one compile
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # for app.obs

import numpy as np  # noqa: E402

from app.obs import RUN_ID, get, setup, span  # noqa: E402

KINDS = "IXYZ"


def parse():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--stages", default="ABCR", help="subset of A,B,C,R (default ABCR)")
    p.add_argument("--errors", default="IXYZ", help="error kinds to inject (default IXYZ)")
    p.add_argument("--runs", type=int, default=1, help="repeat execution N times (compile once)")
    p.add_argument("--reps", type=int, default=100, help="timed shots per stage per run")
    p.add_argument("--rtt-rounds", type=int, default=100_000, help="decode rounds per RTT sample")
    p.add_argument("--rtt-samples", type=int, default=10, help="RTT samples per run")
    p.add_argument("--decoder", default=str(HERE / "libhgp_decoder.dylib"), help="coprocessor dylib")
    p.add_argument("--decoder-symbol", default="hgp_decoder", help="exported CoprocessorFn symbol")
    p.add_argument("--device", default="lightning.qubit", help="controller simulator")
    p.add_argument("--out", default=str(HERE / "results" / "e2e"), help="results directory")
    p.add_argument("--log-level", default=None, help="DEBUG|INFO|WARNING (env PP_LOG_LEVEL)")
    p.add_argument("--log-json", default=None, help="also write JSON-lines log here (env PP_LOG_JSON)")
    p.add_argument("--max-rtt-ns", type=float, default=None, help="fail a run if RTT p50 exceeds this")
    p.add_argument("--max-shot-us", type=float, default=None, help="fail a run if backline shot p99 exceeds this")
    p.add_argument("--fail-fast", action="store_true", help="stop at the first failed run")
    a = p.parse_args()
    a.stages, a.errors = a.stages.upper(), a.errors.upper()
    bad = set(a.stages) - set("ABCR") or set(a.errors) - set(KINDS)
    if bad:
        p.error(f"unknown stage/error letters: {''.join(sorted(bad))}")
    return a


def sysctl(key):
    return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()


def stats_us(ns):
    us = np.asarray(ns) / 1e3
    return {"p50": float(np.percentile(us, 50)), "p95": float(np.percentile(us, 95)),
            "p99": float(np.percentile(us, 99)), "mean": float(us.mean())}


def main():
    a = parse()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    setup(a.log_level, a.log_json)
    log, clog, slog, blog = get("e2e"), get("compile"), get("sim"), get("backline")

    import pennylane as qp
    from codes import Hx, Hz, N
    from qec_circuit import logical_part, make_program

    hw = {"chip": sysctl("machdep.cpu.brand_string"), "p_cores": int(sysctl("hw.perflevel0.physicalcpu")),
          "e_cores": int(sysctl("hw.perflevel1.physicalcpu")), "mem_gb": int(sysctl("hw.memsize")) // 2**30}
    log.info("starting e2e", run_id=RUN_ID, stages=a.stages, errors=a.errors, runs=a.runs, reps=a.reps,
             device=a.device, **hw)

    config = {k: v for k, v in vars(a).items() if k not in ("log_level", "log_json")}
    record_base = {"run_id": RUN_ID, "hardware": hw, "config": config,
                   "python": platform.python_version()}

    # ---- A: circuit
    circuit = None
    if "A" in a.stages:
        with span(log, "circuit spec") as s:
            spec = qp.specs(qp.QNode(logical_part, qp.device("default.qubit", wires=N + 1)))()["resources"]
            per_round = int(Hx.sum() + Hz.sum())
            circuit = {"wires": N + 1, "logical_gates": spec.total_quantum_operations,
                       "logical_depth": spec.circuit_depth, "qec_rounds": N,
                       "cnots_per_shot": per_round * N, "mcm_per_shot": (len(Hx) + len(Hz)) * N,
                       "decodes_per_shot": 2 * N}
            s.update(circuit)
        log.info("circuit: encode logical |0>, apply X.H.Z.H, then 13 inject->measure->decode->correct rounds")

    # ---- compile once
    programs = {}
    if "B" in a.stages:
        with span(clog, "compile control program", device=a.device, decoding="none") as s:
            clog.info("Catalyst lowering Python -> MLIR -> LLVM -> arm64 (once per process)")
            programs["B"] = make_program(qp.device(a.device, wires=N + 1), correct=False)
            programs["B"](0)
    if "C" in a.stages:
        with span(clog, "compile backline program", device=a.device, decoder=a.decoder_symbol) as s:
            ctrl = qp.Controller(name="cpu-controller", device=qp.device(a.device, wires=N + 1))
            fn = qp.CoprocessorFunction(a.decoder_symbol, lib_path=a.decoder)
            coproc = qp.Coprocessor(name="cpu-coproc", coprocessor_fn=fn)
            dev = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="memcpy")
            blog.info("placement: controller thread runs the simulator; coprocessor thread runs the decoder",
                      controller=a.device, coprocessor=a.decoder_symbol, transport="memcpy")
            programs["C"] = make_program(dev, correct=True)
            programs["C"](0)
            ir = getattr(programs["C"], "mlir", "") or ""
            calls = {n: ir.count(f"__catalyst__transport__{n}") for n in ("get_session", "stage_payload", "post", "collect")}
            s.update(ir_lines=ir.count("\n"), **{f"ir_{k}": v for k, v in calls.items()})
        if any(calls.values()):
            blog.info("compiled IR contains Backline transport runtime calls at each decode site", **calls)
        else:
            blog.warning("no transport calls found in compiled IR", hint="decode may have been optimized out")
    if "R" in a.stages:
        with span(clog, "compile rtt probe", coprocessor="echo_coprocessor"):
            import bench_rtt
            bench_rtt.rounds(1)

    # ---- runs
    passed_all = True
    for run in range(1, a.runs + 1):
        rec = dict(record_base, run=run, ts=time.time(), circuit=circuit, stages={}, checks=[])
        rlog = get(f"run{run}")
        rlog.info(f"run {run}/{a.runs} begin")

        for stage in "BC":
            if stage not in programs:
                continue
            prog, lg = programs[stage], (slog if stage == "B" else blog)
            label = "control (no decoding)" if stage == "B" else "backline (live decoding)"
            res = {}
            for k in a.errors:
                z, x = (round(float(v), 4) for v in prog(KINDS.index(k)))
                fixed = (z, x) == (1.0, 1.0)
                res[k] = {"z": z, "x": x, "stabilizers_ok": fixed}
                if stage == "C":
                    ok = fixed
                    msg = f"error {k}: corrected" if ok else f"error {k}: NOT corrected"
                else:
                    ok = fixed if k == "I" else not fixed  # control must break on X/Y/Z
                    msg = (f"error {k}: stabilizers intact (no error injected)" if k == "I" else
                           f"error {k}: stabilizers broken, as expected without a decoder" if ok else
                           f"error {k}: stabilizers intact WITHOUT decoding - check is vacuous")
                (lg.info if ok else lg.error)(msg, stage=stage, z_stab=z, x_stab=x)
                rec["checks"].append({"stage": stage, "error": k, "ok": ok})
            ns = []
            for i in range(a.reps):
                t = time.perf_counter_ns()
                prog(KINDS.index(a.errors[i % len(a.errors)]))
                ns.append(time.perf_counter_ns() - t)
            st = stats_us(ns)
            lg.info(f"{label}: shot latency", stage=stage, reps=a.reps, p50_us=st["p50"], p99_us=st["p99"])
            rec["stages"][stage] = {"stabilizers": res, "shot_us": st}
            if stage == "C" and a.max_shot_us is not None:
                ok = st["p99"] <= a.max_shot_us
                (lg.info if ok else lg.error)(f"shot p99 {'within' if ok else 'OVER'} limit",
                                              p99_us=st["p99"], limit_us=a.max_shot_us)
                rec["checks"].append({"stage": "C", "error": "latency", "ok": ok})

        if "R" in a.stages:
            import bench_rtt
            base = float(np.median([bench_rtt.timed(0, 1)[0] for _ in range(50)]))
            rtt = (bench_rtt.timed(a.rtt_rounds, a.rtt_samples) - base) / a.rtt_rounds
            r = {"min_ns": float(rtt.min()), "p50_ns": float(np.median(rtt)), "max_ns": float(rtt.max()),
                 "call_overhead_us": base / 1e3}
            blog.info("transport round trip (echo, memcpy)", rounds=a.rtt_rounds, samples=a.rtt_samples,
                      p50_ns=r["p50_ns"], min_ns=r["min_ns"], max_ns=r["max_ns"])
            rec["stages"]["R"] = r
            if a.max_rtt_ns is not None:
                ok = r["p50_ns"] <= a.max_rtt_ns
                (blog.info if ok else blog.error)(f"RTT p50 {'within' if ok else 'OVER'} limit",
                                                  p50_ns=r["p50_ns"], limit_ns=a.max_rtt_ns)
                rec["checks"].append({"stage": "R", "error": "latency", "ok": ok})
            if "C" in rec["stages"]:
                shot = rec["stages"]["C"]["shot_us"]["p50"]
                decode_us = 2 * N * r["p50_ns"] / 1e3
                share = decode_us / shot
                rec["budget"] = {"decode_us_per_shot": decode_us, "shot_us": shot, "decode_share": share}
                blog.info("budget: decoding is a small slice of each shot; simulation dominates",
                          decode_us=decode_us, shot_us=shot, decode_pct=100 * share)
            if "B" in rec["stages"] and "C" in rec["stages"]:
                delta = rec["stages"]["C"]["shot_us"]["p50"] - rec["stages"]["B"]["shot_us"]["p50"]
                rec.setdefault("budget", {})["backline_vs_control_us"] = delta
                blog.info("backline cost vs control (decode rounds + per-call session setup)", delta_us=delta)

        rec["passed"] = all(c["ok"] for c in rec["checks"])
        passed_all &= rec["passed"]
        with open(out / "runs.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        (rlog.info if rec["passed"] else rlog.error)(
            f"run {run}/{a.runs} {'PASS' if rec['passed'] else 'FAIL'}",
            checks=len(rec["checks"]), failed=sum(not c["ok"] for c in rec["checks"]))
        if not rec["passed"] and a.fail_fast:
            break

    (log.info if passed_all else log.error)("e2e finished", result="PASS" if passed_all else "FAIL",
                                            records=str(out / "runs.jsonl"))
    return 0 if passed_all else 1


if __name__ == "__main__":
    sys.exit(main())
