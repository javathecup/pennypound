"""Backline memcpy round-trip latency on this machine.

null.qubit controller + the wheel's echo coprocessor (returns the request unchanged), so the
timing isolates the transport. Per-round RTT = (time with K decodes - time with 0) / K, which
cancels the fixed per-call overhead.
"""
import time
from pathlib import Path

import catalyst
import numpy as np
import pennylane as qp

ECHO = str(Path(catalyst.__file__).parent / "lib" / "libecho_coprocessor_cpu.dylib")

ctrl = qp.Controller(name="cpu-controller", device=qp.device("null.qubit", wires=1))
coproc = qp.Coprocessor(name="cpu-coproc", coprocessor_fn=qp.CoprocessorFunction("echo_coprocessor", lib_path=ECHO))
dev = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="memcpy")


@qp.qjit(capture=True, autograph=True)
@qp.set_shots(1)
@qp.qnode(dev, mcm_method="one-shot")
def rounds(k):
    syn = np.array([1, 0, 1, 1, 0, 0], dtype=np.uint8)
    for _ in range(k):
        qp.backline.decode(syn)
    return qp.sample([qp.measure(0)])


def timed(k, reps):
    out = []
    for _ in range(reps):
        t = time.perf_counter_ns()
        rounds(k)
        out.append(time.perf_counter_ns() - t)
    return np.array(out)


if __name__ == "__main__":
    t = time.perf_counter()
    rounds(1)
    print(f"compile: {time.perf_counter() - t:.2f} s")
    K, reps = 100_000, 20
    base = np.median(timed(0, 200))
    per = (timed(K, reps) - base) / K
    print(f"memcpy round trip, {K} rounds x {reps} runs: "
          f"min {per.min():.0f} ns, p50 {np.median(per):.0f} ns, max {per.max():.0f} ns")
    print(f"fixed per-call overhead (0 rounds): {base / 1e3:.1f} us")
