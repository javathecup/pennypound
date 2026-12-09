"""Part 5 of 6: programs, which compile and run the circuits on a placement.

Upstream demo 2 ends with:

    for error_kind, error_name in enumerate(["I", "X", "Y", "Z"]):
        print(error_name, encoded_decoded_circuit(error_kind))

`run_qec` does the same and returns the numbers instead of printing them. Compiling through
Catalyst takes about 60 s per program, so each compiled program is cached per configuration
and later calls only run it.

    run_qec(decoder, errors, decode)   demo 2: [[13,1,3]] code, mean stabilizers per error kind
    run_ghz(backend, n_qubits, shots)  demo 1: GHZ, optionally Steane-encoded by Catalyst over Backline
"""
from __future__ import annotations

import time
from functools import lru_cache
from importlib.metadata import version

import pennylane as qp

from . import placement
from .circuit import ERROR_KINDS, make_encoded_decoded_circuit, make_ghz
from .decoders import DECODERS
from .obs import get, span

log = get("programs")


# --- demo 2: the [[13,1,3]] QEC round ----------------------------------------------------------

@lru_cache(maxsize=8)
def qec_program(decoder: str, decode: bool, device: str):
    dev = placement.backline(DECODERS[decoder], device) if decode else placement.simulator(device)
    return make_encoded_decoded_circuit(dev, decode=decode)


def run_qec(decoder: str = "hgp", errors: str = "IXYZ", decode: bool = True,
            device: str = "lightning.qubit") -> dict[str, tuple[float, float]]:
    """Mean (Z, X) stabilizer per error kind. (1.0, 1.0) means every injected error was corrected."""
    before = qec_program.cache_info().currsize
    program = qec_program(decoder, decode, device)  # builds the device; compiles on first call below
    results = {}
    with span(log, "qec", decoder=decoder if decode else None, decode=decode, errors=errors) as s:
        for name in errors:
            t = time.perf_counter()
            z, x = program(ERROR_KINDS.index(name))
            results[name] = (round(float(z), 4), round(float(x), 4))
            log.debug("error kind done", error=name, z_stab=results[name][0], x_stab=results[name][1],
                      ms=(time.perf_counter() - t) * 1e3)
        s["compiled"] = qec_program.cache_info().currsize > before
    return results


# --- demo 1: GHZ, optionally Steane-encoded ------------------------------------------------------

@lru_cache(maxsize=32)
def ghz_program(backend: str, n_qubits: int, shots: int):
    if backend == "backline":
        # Demo 1: null.qubit controller (returns zeros by design) + upstream Steane decoder, qec_code="steane".
        dev = placement.backline(DECODERS["steane"], "null.qubit", wires=n_qubits, qec_code="steane")
    else:
        dev = placement.simulator("lightning.qubit", wires=n_qubits)
    return make_ghz(dev, n_qubits, shots, backline=backend == "backline")


def run_ghz(backend: str, n_qubits: int, shots: int) -> list[list[int]]:
    before = ghz_program.cache_info().currsize
    with span(log, "ghz", backend=backend, n_qubits=n_qubits, shots=shots) as s:
        samples = ghz_program(backend, n_qubits, shots)()
        s["compiled"] = ghz_program.cache_info().currsize > before
    return [[int(b) for b in row] for row in qp.math.toarray(samples).reshape(shots, n_qubits)]


# --- status ----------------------------------------------------------------------------------------

def backline_status() -> tuple[bool, str]:
    if not hasattr(qp, "Backline"):
        return False, "installed PennyLane has no qp.Backline"
    missing = [f"{d.name} ({d.lib})" for d in DECODERS.values() if not d.available()]
    return (not missing, "ok" if not missing else "missing decoder libraries: " + ", ".join(missing))


def versions() -> dict[str, str]:
    return {p: version(p) for p in ("pennylane", "pennylane-catalyst", "pennylane-lightning")}
