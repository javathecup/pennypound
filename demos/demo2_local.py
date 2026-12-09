"""Demo 2 on this Mac: local CPU controller (lightning.qubit) -> local CPU coprocessor (native
[[13,1,3]] decoder dylib) over the memcpy transport.

Same circuit as PennyLaneAI/backline demos/demo_2: encode logical |0>, apply X·H·Z·H, then for each
of the 13 data wires inject an error, extract syndromes, decode both bases on the coprocessor
(26 Backline rounds per shot), correct, and report <mean Z stabilizer>, <mean X stabilizer>.
Differences: transport memcpy (not RDMA), decoder is an exact lookup table (not Triton BP+OSD).
"""
import time
from pathlib import Path

import numpy as np
import pennylane as qp

from codes import AUX, Hx, Hz, LX, LZ, N, TAU

LIB = str(Path(__file__).with_name("libhgp_decoder.dylib"))

ctrl = qp.Controller(name="cpu-controller", device=qp.device("lightning.qubit", wires=N + 1))
coproc = qp.Coprocessor(name="cpu-coproc", coprocessor_fn=qp.CoprocessorFunction("hgp_decoder", lib_path=LIB))
dev = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="memcpy")


def mean_stabilizer(checks, pauli):
    return qp.dot(
        [1 / len(checks)] * len(checks),
        [qp.prod(*(pauli(wires=int(q)) for q in np.flatnonzero(row))) for row in checks],
    )


def encode_logical_zero():
    encoder = {0: [6, 9, 11], 1: [7, 9, 10, 11, 12], 2: [8, 10, 12], 3: [6, 11], 4: [7, 11, 12], 5: [8, 12]}
    cnots = np.array([[pivot, target] for pivot, targets in encoder.items() for target in targets])
    for pivot in sorted(encoder):
        qp.Hadamard(wires=pivot)
    for control, target in cnots:
        qp.CNOT(wires=[control, target])


def logical_H():
    for w in range(N):
        qp.Hadamard(wires=w)
    for a, b in TAU:
        qp.SWAP(wires=[a, b])


def logical_circuit():
    for w in LX:
        qp.X(wires=w)
    logical_H()
    for w in LZ:
        qp.Z(wires=w)
    logical_H()


def add_error(q, kind):
    if kind == 1:
        qp.X(wires=q)
    elif kind == 2:
        qp.Y(wires=q)
    elif kind == 3:
        qp.Z(wires=q)


def extract_syndromes():
    z_syn = np.zeros(len(Hz), dtype=int)
    for c, row in enumerate(Hz):
        for q in range(N):
            if row[q]:
                qp.CNOT(wires=[q, AUX])
        z_syn[c] = qp.measure(AUX, reset=True)
    x_syn = np.zeros(len(Hx), dtype=int)
    for c, row in enumerate(Hx):
        qp.Hadamard(wires=AUX)
        for q in range(N):
            if row[q]:
                qp.CNOT(wires=[AUX, q])
        qp.Hadamard(wires=AUX)
        x_syn[c] = qp.measure(AUX, reset=True)
    return z_syn, x_syn


def apply_correction(corr, pauli):
    for q in range(N):
        if corr[q]:
            pauli(wires=q)


@qp.qjit(capture=True, autograph=True)
@qp.set_shots(1)
@qp.qnode(dev, mcm_method="one-shot")
def encoded_decoded_circuit(error_kind):
    encode_logical_zero()
    logical_circuit()
    for q in range(N):
        add_error(q, error_kind)
        z_syn, x_syn = extract_syndromes()
        corr_z = qp.backline.decode(x_syn, decoder_id=0)
        corr_x = qp.backline.decode(z_syn, decoder_id=1)
        apply_correction(corr_x, qp.X)
        apply_correction(corr_z, qp.Z)
    return qp.expval(mean_stabilizer(Hz, qp.Z)), qp.expval(mean_stabilizer(Hx, qp.X))


if __name__ == "__main__":
    t0 = time.perf_counter()
    encoded_decoded_circuit(0)
    print(f"compile + first run: {time.perf_counter() - t0:.2f} s")
    for kind, name in enumerate("IXYZ"):
        zs, xs = encoded_decoded_circuit(kind)
        print(name, (float(zs), float(xs)))
    reps = 200
    times = []
    for i in range(reps):
        t = time.perf_counter()
        encoded_decoded_circuit(i % 4)
        times.append(time.perf_counter() - t)
    us = np.array(times) * 1e6
    print(f"steady state, {reps} shots (26 decode rounds each): "
          f"p50 {np.percentile(us, 50):.0f} us, p95 {np.percentile(us, 95):.0f} us, "
          f"p99 {np.percentile(us, 99):.0f} us, mean {us.mean():.0f} us")
