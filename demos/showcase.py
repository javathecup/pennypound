"""Showcase: a QEC circuit, compiled and simulated, then the same circuit with Backline decoding live.

  A. Circuit   - [[13,1,3]] hypergraph-product code: encode, logical X·H·Z·H, 13 error/QEC rounds
  B. Simulate  - Catalyst compiles it, lightning.qubit runs it. Syndromes measured, never decoded.
  C. Backline  - same circuit; each round's syndromes go to a coprocessor (native decoder on its
                 own CPU thread) over Backline's memcpy transport, corrections come back mid-shot.

Writes demos/results/showcase.json and demos/results/circuit.txt.
"""
import json
import platform
import subprocess
import time
from pathlib import Path

import numpy as np
import pennylane as qp

from codes import Hx, Hz, N
from qec_circuit import logical_part, make_program

OUT = Path(__file__).with_name("results")
OUT.mkdir(exist_ok=True)
DECODER = str(Path(__file__).with_name("libhgp_decoder.dylib"))
KINDS = "IXYZ"


def sysctl(key):
    return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()


def pct(a, p):
    return float(np.percentile(a, p))


def time_calls(fn, reps):
    out = []
    for i in range(reps):
        t = time.perf_counter_ns()
        fn(i % 4)
        out.append(time.perf_counter_ns() - t)
    return np.array(out) / 1e3  # us


def stabilizers(prog):
    return {k: [round(float(v), 4) for v in prog(i)] for i, k in enumerate(KINDS)}


def header(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


results = {
    "hardware": {
        "chip": sysctl("machdep.cpu.brand_string"),
        "performance_cores": int(sysctl("hw.perflevel0.physicalcpu")),
        "efficiency_cores": int(sysctl("hw.perflevel1.physicalcpu")),
        "memory_gb": int(sysctl("hw.memsize")) // 2**30,
        "os": platform.platform(),
    }
}
hw = results["hardware"]
print(f"{hw['chip']}: {hw['performance_cores']}P + {hw['efficiency_cores']}E cores, {hw['memory_gb']} GB")

# ---------------------------------------------------------------- A. circuit
header("A. CIRCUIT  [[13,1,3]] hypergraph-product code, 13 data + 1 ancilla wire")
spec_dev = qp.device("default.qubit", wires=N + 1)
logical = qp.QNode(logical_part, spec_dev)
specs = qp.specs(logical)()["resources"]
(OUT / "circuit.txt").write_text(qp.draw(logical, max_length=200)())
per_round_cnots = int(Hx.sum() + Hz.sum())
results["circuit"] = {
    "wires": N + 1,
    "encode_and_logical_gates": {str(k): int(v) for k, v in specs.quantum_operations.items()},
    "encode_and_logical_depth": specs.circuit_depth,
    "qec_rounds": N,
    "per_round": {"stabilizer_cnots": per_round_cnots, "mid_circuit_measurements": len(Hx) + len(Hz),
                  "decode_calls": 2},
    "per_shot": {"stabilizer_cnots": per_round_cnots * N, "mid_circuit_measurements": (len(Hx) + len(Hz)) * N,
                 "decode_calls": 2 * N},
}
c = results["circuit"]
print(f"encode + logical X.H.Z.H : {specs.total_quantum_operations} gates, depth {specs.circuit_depth} "
      f"(drawing in results/circuit.txt)")
print(f"per shot                 : {N} QEC rounds = {c['per_shot']['stabilizer_cnots']} CNOTs, "
      f"{c['per_shot']['mid_circuit_measurements']} mid-circuit measurements, "
      f"{c['per_shot']['decode_calls']} decode calls")

# ---------------------------------------------------------------- B. simulate, no Backline
header("B. COMPILE + SIMULATE  Catalyst -> lightning.qubit, syndromes NOT decoded")
print("compiling (Catalyst: Python -> MLIR -> LLVM -> native arm64)...", flush=True)
plain = make_program(qp.device("lightning.qubit", wires=N + 1), correct=False)
t = time.perf_counter()
plain(0)
compile_b = time.perf_counter() - t
stab_b = stabilizers(plain)
shot_b = time_calls(plain, 100)
results["simulate_only"] = {"compile_s": round(compile_b, 2), "stabilizers": stab_b,
                            "shot_us": {"p50": pct(shot_b, 50), "p99": pct(shot_b, 99)}}
print(f"compile {compile_b:.1f} s | shot p50 {pct(shot_b, 50):.0f} us")
for k, v in stab_b.items():
    print(f"  error {k}: <Z stabs>={v[0]:+.3f} <X stabs>={v[1]:+.3f}  {'ok' if v == [1.0, 1.0] else 'BROKEN'}")

# ---------------------------------------------------------------- C. with Backline
header("C. WITH BACKLINE  controller: lightning.qubit | coprocessor: native decoder | memcpy")
ctrl = qp.Controller(name="cpu-controller", device=qp.device("lightning.qubit", wires=N + 1))
coproc = qp.Coprocessor(name="cpu-coproc",
                        coprocessor_fn=qp.CoprocessorFunction("hgp_decoder", lib_path=DECODER))
backline = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="memcpy")
print("compiling (adds Backline transport session + runtime calls)...", flush=True)
corrected = make_program(backline, correct=True)
t = time.perf_counter()
corrected(0)
compile_c = time.perf_counter() - t
stab_c = stabilizers(corrected)
shot_c = time_calls(corrected, 200)

ir = getattr(corrected, "mlir", "") or ""
transport_calls = {name: ir.count(f"__catalyst__transport__{name}")
                   for name in ("get_session", "stage_payload", "post", "collect")}

import bench_rtt  # echo coprocessor: transport alone, no decoding work

bench_rtt.rounds(1)
K = 100_000
base = np.median([bench_rtt.timed(0, 1)[0] for _ in range(100)])
rtt_ns = (bench_rtt.timed(K, 10) - base) / K

decode_us = 2 * N * np.median(rtt_ns) / 1e3
results["backline"] = {
    "compile_s": round(compile_c, 2),
    "stabilizers": stab_c,
    "shot_us": {"p50": pct(shot_c, 50), "p95": pct(shot_c, 95), "p99": pct(shot_c, 99)},
    "transport_calls_in_compiled_ir": transport_calls,
    "memcpy_rtt_ns": {"min": float(rtt_ns.min()), "p50": float(np.median(rtt_ns)), "max": float(rtt_ns.max())},
    "decode_us_per_shot": decode_us,
    "decode_share_of_shot": decode_us / pct(shot_c, 50),
    "backline_overhead_vs_simulate_us": pct(shot_c, 50) - pct(shot_b, 50),
}
r = results["backline"]
print(f"compile {compile_c:.1f} s | shot p50 {r['shot_us']['p50']:.0f} us, p99 {r['shot_us']['p99']:.0f} us")
for k, v in stab_c.items():
    print(f"  error {k}: <Z stabs>={v[0]:+.3f} <X stabs>={v[1]:+.3f}  {'ok' if v == [1.0, 1.0] else 'BROKEN'}")
if any(transport_calls.values()):
    print(f"compiled program contains Backline runtime calls: {transport_calls}")
print(f"transport round trip     : p50 {r['memcpy_rtt_ns']['p50']:.0f} ns "
      f"(min {r['memcpy_rtt_ns']['min']:.0f}, max {r['memcpy_rtt_ns']['max']:.0f})")
print(f"decoding per shot        : {2 * N} x RTT = {decode_us:.1f} us "
      f"= {100 * r['decode_share_of_shot']:.2f}% of the shot; the rest is state-vector simulation")

(OUT / "showcase.json").write_text(json.dumps(results, indent=2))
print(f"\nwrote {OUT / 'showcase.json'}")
