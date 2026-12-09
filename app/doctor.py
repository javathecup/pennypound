"""Component health checks that never compile: seconds, not minutes.

Each check covers one working part and says what it proves:

    python      interpreter version
    stack       pennylane / catalyst / lightning versions vs the ones this package is built for
    source      vendor/pennylane checked out at the matching tag (Mac dev setup only)
    toolchain   a C compiler on PATH (Catalyst links every program it compiles)
    transport   Backline's memcpy transport libraries inside the Catalyst install
    decoders    each decoder library loads and exports its symbol
    abi         each decoder called directly through Backline's 16-byte frame corrects every single-qubit error
    simulator   lightning.qubit runs a 2-qubit circuit (no Catalyst)
    devices     which Catalyst devices are installed, and what device="auto" picks
    limits      the classical-resource guard: memory budget, qubit cap, time per call
    backline    a Backline placement (controller + coprocessor + memcpy) can be constructed
    files       every input file parses and points at a loadable circuit
    api         FastAPI layer importable (optional)
    container   Docker reachable and the pennypound images present (optional)

Status: ok, warn (works, but something is off or optional is missing), fail (a part is broken).
"""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import STACK
from .obs import get

log = get("doctor")

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Check:
    name: str
    status: str  # ok | warn | fail | skip
    detail: str
    ms: float = 0.0


# --- individual checks: each returns (status, detail) ------------------------------------------

def check_python():
    v = sys.version_info
    return ("ok" if v >= (3, 11) else "fail"), f"{v.major}.{v.minor}.{v.micro} at {sys.executable}"


def check_stack():
    from .jobs import versions

    got = versions()
    bad = {k: v for k, v in got.items() if v != STACK[k]}
    if any(v == "missing" for v in got.values()):
        return "fail", f"missing: {', '.join(k for k, v in got.items() if v == 'missing')}"
    return ("warn", f"version mismatch {bad}; expected {STACK}") if bad else ("ok", ", ".join(f"{k} {v}" for k, v in got.items()))


def check_source():
    repo = ROOT / "vendor" / "pennylane"
    if not repo.is_dir():
        return "skip", "no vendor/pennylane (fine in the container: PennyLane comes from the image)"
    try:
        tag = subprocess.run(["git", "-C", str(repo), "describe", "--tags", "--exact-match"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return "warn", f"can't read the tag: {e}"
    want = "v" + STACK["pennylane"]
    return ("ok", f"vendor/pennylane at {tag}") if tag == want else ("warn", f"vendor/pennylane at {tag or 'untagged commit'}, expected {want}")


def check_toolchain():
    found = [c for c in ("cc", "clang", "gcc") if shutil.which(c)]
    return ("ok", f"found {', '.join(found)}") if found else ("fail", "no C compiler on PATH; Catalyst can't link programs")


def check_transport():
    import catalyst

    from .decoders import SHLIB

    lib = Path(catalyst.__file__).parent / "lib"
    need = [f"libcatalyst_transport_memcpy_{r}{SHLIB}" for r in ("controller", "coprocessor")]
    missing = [n for n in need if not (lib / n).is_file()]
    return ("fail", f"missing in {lib}: {missing}") if missing else ("ok", f"memcpy controller + coprocessor in {lib}")


_FN = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p)


def _load(decoder):
    lib = ctypes.CDLL(str(decoder.lib))
    fn = getattr(lib, decoder.symbol)
    fn.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    fn.restype = ctypes.c_size_t
    return fn


def _frame(value: bytes, decoder_id: int) -> ctypes.Array:
    """Backline b1 request frame: {u64 value; u32 decoder_id; u32 seq} = 16 bytes."""
    buf = (ctypes.c_uint8 * 16)()
    ctypes.memmove(buf, value.ljust(8, b"\0")[:8], 8)
    ctypes.memmove(ctypes.addressof(buf) + 8, decoder_id.to_bytes(4, "little"), 4)
    return buf


def check_decoders():
    from .decoders import DECODERS

    lines, status = [], "ok"
    for d in DECODERS.values():
        if not d.available():
            status = "fail"
            lines.append(f"{d.name}: missing {d.lib}")
            continue
        try:
            _load(d)
            lines.append(f"{d.name}: {d.symbol} in {d.lib.name}")
        except (OSError, AttributeError) as e:
            status = "fail"
            lines.append(f"{d.name}: {e}")
    return status, "; ".join(lines)


def _abi_hgp(fn) -> str:
    """Every single X error (Z checks, decoder_id 1) and Z error (X checks, decoder_id 0) on 13 qubits."""
    import numpy as np

    from .codes import Hx, Hz, LX, LZ, N

    for did, H, L in ((1, np.array(Hz), LZ), (0, np.array(Hx), LX)):
        for q in range(N):
            e = np.zeros(N, dtype=int); e[q] = 1
            syn = int(sum(int(b) << i for i, b in enumerate(H @ e % 2)))
            out = ctypes.c_uint64()
            n = fn(_frame(syn.to_bytes(8, "little"), did), 16, ctypes.byref(out), 8, None)
            corr = np.array([(out.value >> k) & 1 for k in range(N)])
            r = (e + corr) % 2
            if n != 8 or (H @ r % 2).any() or r[list(L)].sum() % 2:
                raise AssertionError(f"decoder_id {did}, error on qubit {q}: correction {out.value:#x} doesn't fix it")
    return f"26/26 single-qubit errors corrected through the b1 frame ({2 * N} calls)"


def _abi_steane(fn) -> str:
    """Every single-qubit error; syndrome bytes = 3 checks, check 0 first (upstream SteaneLut)."""
    masks = (0x78, 0x36, 0x1B)  # qubit k <-> bit (6 - k)
    for q in range(7):
        e = 1 << (6 - q)
        syn = bytes(bin(m & e).count("1") % 2 for m in masks)
        out = ctypes.c_int64()
        n = fn(_frame(syn, 0), 16, ctypes.byref(out), 8, None)
        if n != 8 or out.value != q:
            raise AssertionError(f"error on qubit {q}: decoder said {out.value}")
    return "7/7 single-qubit errors located through the b1 frame"


def _abi_echo(fn) -> str:
    value = 0x0123456789ABCDEF
    out = ctypes.c_uint64()
    n = fn(_frame(value.to_bytes(8, "little"), 0), 16, ctypes.byref(out), 8, None)
    if n < 8 or out.value != value:
        raise AssertionError(f"sent {value:#x}, got {out.value:#x} ({n} bytes)")
    return "returns its input unchanged"


def check_abi():
    from .decoders import DECODERS

    tests = {"hgp": _abi_hgp, "steane": _abi_steane, "echo": _abi_echo}
    lines, status = [], "ok"
    for name, test in tests.items():
        d = DECODERS[name]
        if not d.available():
            lines.append(f"{name}: skipped (library missing)")
            status = "fail"
            continue
        try:
            lines.append(f"{name}: {test(_load(d))}")
        except Exception as e:  # noqa: BLE001
            status = "fail"
            lines.append(f"{name}: FAILED {e}")
        log.debug("abi", decoder=name, result=lines[-1])
    return status, "; ".join(lines)


def check_simulator():
    import pennylane as qp

    dev = qp.device("lightning.qubit", wires=2)

    @qp.qnode(dev)
    def bell():
        qp.Hadamard(0)
        qp.CNOT([0, 1])
        return qp.expval(qp.PauliZ(0) @ qp.PauliZ(1))

    zz = float(bell())
    return ("ok" if abs(zz - 1) < 1e-9 else "fail"), f"lightning.qubit Bell <ZZ> = {zz:.6f} (expect 1)"


def check_devices():
    """Catalyst devices installed here; see docs/catalyst-devices.md for which fit this host."""
    import pennylane as qp

    from .placement import AUTO_KOKKOS_MAX_WIRES, resolve_device

    known = ["lightning.qubit", "lightning.kokkos", "null.qubit", "qrack.simulator", "braket.local.qubit",
             "lightning.gpu", "lightning.amdgpu"]
    have = [d for d in known if d in qp.plugin_devices]
    auto = f"auto -> {resolve_device('auto', 14)} (<= {AUTO_KOKKOS_MAX_WIRES} wires), {resolve_device('auto', 20)} (more)"
    return ("ok" if "lightning.qubit" in have else "fail"), f"{', '.join(have)}; {auto}"


def check_limits():
    """The classical-resource guard's current limits (app/limits.py): past them, QUANTUM-REQUIRED.txt."""
    from .limits import Limits, human_bytes, machine

    lim = Limits.from_env()
    m = machine()
    return "ok", (f"{m['chip']}, {human_bytes(m['memory_bytes'])} RAM; budget {human_bytes(lim.mem_budget_bytes)} "
                  f"(<= {lim.max_wires_by_memory()} qubits), max {lim.max_call_s:g} s per call"
                  + (f", max {lim.max_wires} qubits" if lim.max_wires else ""))


def check_backline():
    import pennylane as qp

    from . import placement
    from .decoders import DECODERS

    if not hasattr(qp, "Backline"):
        return "fail", "this PennyLane has no qp.Backline"
    dev = placement.backline(DECODERS["hgp"])
    return "ok", f"{type(dev).__name__}: cpu-controller (lightning.qubit, 14 wires) + cpu-coproc (hgp) over memcpy"


def check_files(inputs_dir: Path = Path("inputs")):
    from .jobs import load_job

    files = sorted([*inputs_dir.glob("*.toml"), *inputs_dir.glob("*.json")])
    if not files:
        return "warn", f"no input files in {inputs_dir}"
    bad = []
    for f in files:
        try:
            load_job(f)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{f.name}: {e}")
    return ("fail", "; ".join(bad)) if bad else ("ok", f"{len(files)} input files parse and load their circuits")


def check_api():
    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError as e:
        return "warn", f"optional HTTP layer not installed ({e.name}); `pip install -e '.[api]'`"
    return "ok", "fastapi + uvicorn importable"


def check_container():
    if Path("/.dockerenv").exists():
        return "skip", "running inside a container"
    if not shutil.which("docker"):
        return "warn", "docker CLI not found"
    try:
        r = subprocess.run(["docker", "images", "pennypound/*", "--format", "{{.Repository}}:{{.Tag}}"],
                           capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return "warn", "docker didn't answer within 15 s"
    if r.returncode:
        return "warn", "docker daemon not reachable (colima start)"
    images = r.stdout.split()
    return ("ok" if images else "warn"), (", ".join(images) if images else "no pennypound images (scripts/docker.sh base && build)")


CHECKS: dict[str, Callable] = {
    "python": check_python, "stack": check_stack, "source": check_source, "toolchain": check_toolchain,
    "transport": check_transport, "decoders": check_decoders, "abi": check_abi, "simulator": check_simulator,
    "devices": check_devices, "limits": check_limits, "backline": check_backline, "files": check_files, "api": check_api, "container": check_container,
}


def run(only: list[str] | None = None, skip: list[str] | None = None) -> list[Check]:
    results = []
    for name, fn in CHECKS.items():
        if (only and name not in only) or (skip and name in skip):
            continue
        t = time.perf_counter()
        try:
            status, detail = fn()
        except Exception as e:  # noqa: BLE001 - a crashing check is a failed check
            status, detail = "fail", f"{type(e).__name__}: {e}"
        c = Check(name, status, detail, (time.perf_counter() - t) * 1e3)
        {"ok": log.info, "skip": log.info, "warn": log.warning, "fail": log.error}[status](
            f"{name}: {status}", detail=detail, ms=c.ms)
        results.append(c)
    return results
