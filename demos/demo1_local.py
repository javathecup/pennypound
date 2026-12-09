"""Demo 1 on this Mac: local CPU controller -> local CPU Steane decoder over memcpy, qec_code="steane".

Runs the logical GHZ twice: on null.qubit (upstream's reference, all zeros by design) and on
lightning.qubit (a real simulation, so every shot should be 000 or 111).
"""
import sys
import time
from collections import Counter
from pathlib import Path

import catalyst
import numpy as np
import pennylane as qp

STEANE = str(Path(catalyst.__file__).parent / "lib" / "libsteane_coprocessor_cpu.dylib")


def build(device_name, wires, shots):
    ctrl = qp.Controller(name="cpu-controller", device=qp.device(device_name, wires=wires))
    coproc = qp.Coprocessor(name="cpu-coproc", coprocessor_fn=qp.CoprocessorFunction("steane_coprocessor", lib_path=STEANE))
    dev = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="memcpy", qec_code="steane")

    @qp.qjit(capture=True)
    @qp.set_shots(shots)
    @qp.qnode(dev, mcm_method="one-shot")
    def ghz():
        qp.Hadamard(0)
        qp.CNOT([0, 1])
        qp.CNOT([1, 2])
        return qp.sample([qp.measure(0), qp.measure(1), qp.measure(2)])

    return ghz


def run(device_name, wires, shots, reps):
    ghz = build(device_name, wires, shots)
    t = time.perf_counter()
    samples = np.asarray(ghz())
    compile_s = time.perf_counter() - t
    times = []
    for _ in range(reps):
        t = time.perf_counter()
        ghz()
        times.append(time.perf_counter() - t)
    ms = np.array(times) * 1e3
    counts = Counter("".join(map(str, r)) for r in samples.astype(int))
    print(f"[{device_name}] compile+first {compile_s:.2f} s | counts {dict(counts)} | "
          f"{shots} shots/call: p50 {np.median(ms):.2f} ms ({np.median(ms) * 1e3 / shots:.1f} us/shot)")


if __name__ == "__main__":
    which = sys.argv[1:] or ["null", "lightning"]
    if "null" in which:
        run("null.qubit", 3, 1000, 20)
    if "lightning" in which:
        run("lightning.qubit", 3, 1000, 5)
