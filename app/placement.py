"""Part 3 of 6: placement, which part runs where.

Upstream demo 2:

    from placement import REMOTE_CPU_CTRL, REMOTE_GPU_COPROC     # hosts and executors from machines.toml
    ctrl   = qp.Controller(name="cpu-controller", device=qp.device("lightning.qubit", wires=N + 1), **REMOTE_CPU_CTRL)
    coproc = qp.Coprocessor(name="gpu-coproc", coprocessor_fn=hgp_bp_osd_decoder, **REMOTE_GPU_COPROC)
    dev    = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="rdma")

On this Mac both nodes live in one process and talk over `memcpy`; there are no remote
hosts, so the REMOTE_* keyword sets are simply absent:

    controller    lightning.qubit (or null.qubit), a thread in this process: runs the circuit, sends syndromes
    coprocessor   a CPU decoder from decoders.py, a thread in this process: returns corrections
    transport     memcpy, ~0.84 us per round trip on this machine

`simulator()` is the same circuit with no Backline at all, for the "no decoding" control.
"""
from __future__ import annotations

import pennylane as qp

from .codes import N
from .decoders import Decoder
from .obs import get

log = get("placement")

QEC_WIRES = N + 1  # 13 data wires + the AUX wire every stabilizer measurement reuses


def controller(device: str = "lightning.qubit", wires: int = QEC_WIRES) -> qp.Controller:
    """The classical host driving the simulator. Upstream adds **REMOTE_CPU_CTRL to run it on another machine."""
    log.debug("controller", name="cpu-controller", device=device, wires=wires, where="this process")
    return qp.Controller(name="cpu-controller", device=qp.device(device, wires=wires))


def coprocessor(decoder: Decoder) -> qp.Coprocessor:
    """The node running the decoder. Upstream adds **REMOTE_GPU_COPROC and names it "gpu-coproc"."""
    log.debug("coprocessor", name="cpu-coproc", decoder=decoder.name, where="this process")
    return qp.Coprocessor(name="cpu-coproc", coprocessor_fn=decoder.coprocessor_fn())


def backline(decoder: Decoder, device: str = "lightning.qubit", wires: int = QEC_WIRES,
             qec_code: str | None = None) -> qp.Backline:
    """Controller + coprocessor + transport: passed to a QNode in place of a device.

    qec_code="steane" asks Catalyst to encode the circuit itself (demo 1); without it, the circuit
    does its own encoding and calls qp.backline.decode explicitly (demo 2, circuit.py).
    """
    kwargs = {"qec_code": qec_code} if qec_code else {}
    log.debug("backline", transport="memcpy", decoder=decoder.name, device=device, wires=wires,
              qec_code=qec_code or "none (circuit encodes and calls qp.backline.decode itself)")
    return qp.Backline(controller=controller(device, wires), coprocessors=[coprocessor(decoder)],
                       transport="memcpy", **kwargs)


# Measured on this Mac (docs/catalyst-devices.md): lightning.kokkos is up to 24x faster per call up to
# ~16 qubits and 21% faster per [[13,1,3]] QEC shot; lightning.qubit wins from ~18 qubits.
AUTO_KOKKOS_MAX_WIRES = 16


def resolve_device(device: str, wires: int) -> str:
    """'auto' -> the measured best simulator for this many wires; anything else passes through."""
    if device != "auto":
        return device
    import pennylane as qp

    pick = "lightning.kokkos" if wires <= AUTO_KOKKOS_MAX_WIRES and "lightning.kokkos" in qp.plugin_devices else "lightning.qubit"
    log.debug("device auto", wires=wires, picked=pick, rule=f"kokkos if installed and wires <= {AUTO_KOKKOS_MAX_WIRES}")
    return pick


def simulator(device: str = "lightning.qubit", wires: int = QEC_WIRES):
    """No Backline: the circuit runs, but nothing decodes. Used as the control."""
    log.debug("simulator (no Backline)", device=device, wires=wires)
    return qp.device(device, wires=wires)


def describe(decoder: Decoder, device: str = "lightning.qubit") -> dict:
    """The placement in words, for /setup."""
    return {
        "controller": {"name": "cpu-controller", "device": device, "wires": QEC_WIRES, "where": "this process"},
        "coprocessor": {"name": "cpu-coproc", "decoder": decoder.name, "symbol": decoder.symbol,
                        "lib": str(decoder.lib), "where": "this process"},
        "transport": "memcpy",
        "upstream_demo_2": {"controller": "remote CPU", "coprocessor": "remote GPU (Triton BP-OSD)", "transport": "rdma"},
    }
