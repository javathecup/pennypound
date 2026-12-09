"""Part 4 of 6: the circuit, following upstream demo 2 function for function.

One shot of `encoded_decoded_circuit(error_kind)`:

    encode_logical_zero()            13 data qubits hold one logical |0>
    logical_circuit()                logical X, H, Z, H
    for each data qubit:
        add_error(q, error_kind)     0=I, 1=X, 2=Y, 3=Z on that one qubit
        extract_syndromes()          measure the 6 Z checks and 6 X checks through AUX -> two syndromes
        qp.backline.decode(...)      round trip to the coprocessor, inside the shot
        apply_correction(...)        fix the live qubits
    return mean Z and X stabilizers  both 1.0 when every error was corrected

decode=False builds the same circuit without the decode/correct step: the control, where X/Y/Z
errors leave the stabilizers broken (-0.333).

The names and bodies match upstream so the two files can be read side by side; only the imports
differ (`pennylane` instead of `pennylane2`, `.codes` instead of `codes`).
"""
from __future__ import annotations

import numpy as np
import pennylane as qp

import os

from .codes import AUX, Hx, Hz, LX, LZ, N, TAU
from .obs import get

log = get("circuit")

ERROR_KINDS = ["I", "X", "Y", "Z"]


def catalyst_debug() -> dict:
    """Extra qjit options from the environment, for looking inside Catalyst's compile:

        PP_CATALYST_VERBOSE=1     Catalyst prints each compilation stage
        PP_CATALYST_LOG=path      ... into this file instead of stderr
        PP_KEEP_IR=1              keep the MLIR/LLVM IR of every stage (in a folder named after the function)
    """
    opts = {}
    if os.environ.get("PP_CATALYST_VERBOSE"):
        opts["verbose"] = True
        if path := os.environ.get("PP_CATALYST_LOG"):
            opts["logfile"] = open(path, "a")  # noqa: SIM115 - Catalyst writes to it during compile
    if os.environ.get("PP_KEEP_IR"):
        opts["keep_intermediate"] = True
    if opts:
        log.debug("catalyst debug options", **{k: (v if isinstance(v, bool) else getattr(v, "name", str(v))) for k, v in opts.items()})
    return opts


def mean_stabilizer(checks, pauli):
    return qp.dot(
        [1 / len(checks)] * len(checks),
        [qp.prod(*(pauli(wires=int(q)) for q in np.flatnonzero(row))) for row in checks],
    )


def encode_logical_zero():
    encoder = {
        0: [6, 9, 11],
        1: [7, 9, 10, 11, 12],
        2: [8, 10, 12],
        3: [6, 11],
        4: [7, 11, 12],
        5: [8, 12],
    }
    # An array, not encoder.items(), so AutoGraph can compile the loop.
    cnots = np.array([[pivot, target] for pivot, targets in encoder.items() for target in targets])
    for pivot in sorted(encoder):
        qp.Hadamard(wires=pivot)
    for control, target in cnots:
        qp.CNOT(wires=[control, target])


def logical_X():
    for w in LX:
        qp.X(wires=w)


def logical_Z():
    for w in LZ:
        qp.Z(wires=w)


def logical_H():
    for w in range(N):
        qp.Hadamard(wires=w)
    for a, b in TAU:
        qp.SWAP(wires=[a, b])


def logical_circuit():
    logical_X()
    logical_H()
    logical_Z()
    logical_H()


def add_error(error_qubit, error_kind):
    """Apply I/X/Y/Z to one chosen data qubit. error_kind: 0=I, 1=X, 2=Y, 3=Z."""
    if error_kind == 1:
        qp.X(wires=error_qubit)
    elif error_kind == 2:
        qp.Y(wires=error_qubit)
    elif error_kind == 3:
        qp.Z(wires=error_qubit)


def extract_syndromes():
    """Measure every stabilizer and return the Z and X syndrome bits."""
    z_syndrome = np.zeros(len(Hz), dtype=int)
    for check, row in enumerate(Hz):
        for q in range(N):
            if row[q]:
                qp.CNOT(wires=[q, AUX])
        z_syndrome[check] = qp.measure(AUX, reset=True)

    x_syndrome = np.zeros(len(Hx), dtype=int)
    for check, row in enumerate(Hx):
        qp.Hadamard(wires=AUX)
        for q in range(N):
            if row[q]:
                qp.CNOT(wires=[AUX, q])
        qp.Hadamard(wires=AUX)
        x_syndrome[check] = qp.measure(AUX, reset=True)

    return z_syndrome, x_syndrome


def apply_correction(correction, pauli):
    """Apply `pauli` to every data qubit whose correction bit is set."""
    for q in range(N):
        if correction[q]:
            pauli(wires=q)


def make_encoded_decoded_circuit(dev, decode: bool = True):
    """Upstream's `encoded_decoded_circuit`, built for a given device (from placement.py).

    Upstream decorates a module-level function with a fixed `dev`; here the device is a parameter so
    the same circuit runs with Backline (decode=True) and without it (decode=False, the control).
    """

    log.debug("build encoded_decoded_circuit", decode=decode, device=type(dev).__name__,
              qec_rounds=N, decodes_per_shot=2 * N if decode else 0,
              mid_circuit_measurements=N * (len(Hz) + len(Hx)), note="Catalyst compiles on the first call")

    @qp.qjit(capture=True, autograph=True, **catalyst_debug())
    @qp.set_shots(1)
    @qp.qnode(dev, mcm_method="one-shot")
    def encoded_decoded_circuit(error_kind):
        encode_logical_zero()
        logical_circuit()

        for error_qubit in range(N):
            add_error(error_qubit, error_kind)

            z_syndrome, x_syndrome = extract_syndromes()

            if decode:
                correction_z = qp.backline.decode(x_syndrome, decoder_id=0)
                correction_x = qp.backline.decode(z_syndrome, decoder_id=1)

                apply_correction(correction_x, qp.X)
                apply_correction(correction_z, qp.Z)

        return (qp.expval(mean_stabilizer(Hz, qp.Z)), qp.expval(mean_stabilizer(Hx, qp.X)))

    return encoded_decoded_circuit


def logical_part():
    """Just the encoded logical circuit (no QEC rounds), for drawing and resource counts."""
    encode_logical_zero()
    logical_circuit()
    return qp.state()


def make_ghz(dev, n_qubits: int, shots: int, backline: bool):
    """Demo 1's circuit: a GHZ state. With qec_code="steane", Catalyst encodes it in the Steane code."""

    log.debug("build ghz", n_qubits=n_qubits, shots=shots, backline=backline, device=type(dev).__name__)

    @qp.qjit(**({"capture": True} if backline else {}), **catalyst_debug())
    @qp.set_shots(shots)
    @qp.qnode(dev, mcm_method="one-shot" if backline else None)
    def ghz():
        qp.Hadamard(0)
        for i in range(n_qubits - 1):
            qp.CNOT([i, i + 1])
        if backline:
            return qp.sample([qp.measure(i) for i in range(n_qubits)])
        return qp.sample(wires=range(n_qubits))

    return ghz
