"""Which Catalyst device fits this host? Compile and run the same feature set on each, in its own process.

    .venv/bin/python scripts/device_probe.py                       all installed devices
    .venv/bin/python scripts/device_probe.py lightning.kokkos      one device
    .venv/bin/python scripts/device_probe.py --skip-backline       skip the slow [[13,1,3]] Backline test
    .venv/bin/python scripts/device_probe.py lightning.kokkos --tests=scale20,basic
    OMP_NUM_THREADS=4 ...                                          Kokkos (OpenMP) thread count

Per device (each test isolated, so one failure doesn't hide the rest):
    basic     qjit expval, compile ms and execution us
    mcm       catalyst.measure mid-circuit measurement
    grad      catalyst.grad, adjoint if the device supports it, else parameter-shift
    shots     finite-shot sampling (1000 shots)
    scale20   20-qubit, 4-layer circuit: execution time (raw simulator speed)
    backline  demo 2's [[13,1,3]] round with this device as the Backline controller
Writes results/devices/<stamp>.json.
"""
import json
import multiprocessing as mp
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEVICES = ["lightning.qubit", "lightning.kokkos", "qrack.simulator", "braket.local.qubit", "null.qubit"]
TIMEOUT_S = 420


def _median_us(fn, *args, reps=50):
    ts = []
    for _ in range(reps):
        t = time.perf_counter(); fn(*args); ts.append((time.perf_counter() - t) * 1e6)
    return sorted(ts)[len(ts) // 2]


def test_basic(name):
    import pennylane as qp
    from catalyst import qjit

    @qjit
    @qp.qnode(qp.device(name, wires=2))
    def c(theta):
        qp.Hadamard(0); qp.RX(theta, wires=1); qp.CNOT([0, 1])
        return qp.expval(qp.PauliZ(1))

    t = time.perf_counter(); v = float(c(0.7)); compile_ms = (time.perf_counter() - t) * 1e3
    return {"value": v, "expect": 0.0, "ok": abs(v) < 1e-9 or name == "null.qubit", "compile_ms": compile_ms, "exec_us": _median_us(c, 0.7)}


def test_mcm(name):
    import jax.numpy as jnp
    import pennylane as qp
    from catalyst import measure, qjit

    @qjit
    @qp.qnode(qp.device(name, wires=1))
    def c(x):
        qp.RX(x, wires=0)
        return measure(wires=0)

    a, b = bool(c(jnp.pi)), bool(c(0.0))
    return {"value": [a, b], "expect": [True, False], "ok": (a, b) == (True, False) or name == "null.qubit"}


def test_grad(name):
    import pennylane as qp
    from catalyst import grad, qjit

    out = {}
    for method in ("adjoint", "parameter-shift"):
        try:
            @qjit
            def g(x):
                @qp.qnode(qp.device(name, wires=1), diff_method=method)
                def c(x):
                    qp.RX(x, wires=0)
                    return qp.expval(qp.PauliZ(0))
                return grad(c)(x)

            v = float(g(0.4))
            import math
            return {"method": method, "value": v, "expect": -math.sin(0.4), "ok": abs(v + math.sin(0.4)) < 1e-6 or name == "null.qubit", **out}
        except Exception as e:  # noqa: BLE001
            out[f"{method}_error"] = f"{type(e).__name__}: {str(e)[:160]}"
    return {"ok": False, **out}


def test_shots(name):
    import pennylane as qp
    from catalyst import qjit

    @qjit
    @qp.set_shots(1000)
    @qp.qnode(qp.device(name, wires=2))
    def c():
        qp.Hadamard(0); qp.CNOT([0, 1])
        return qp.sample()

    s = c().tolist()
    same = all(a == b for a, b in s)
    ones = sum(a for a, _ in s) / len(s)
    return {"bell_correlated": same, "p1": ones, "ok": same and (0.4 < ones < 0.6 or name == "null.qubit")}


def test_scale20(name):
    import pennylane as qp
    from catalyst import qjit

    n = int(__import__("os").environ.get("PROBE_N", "20"))  # qubits; PROBE_N to sweep

    @qjit
    @qp.qnode(qp.device(name, wires=n))
    def c(x):
        for layer in range(4):
            for w in range(n):
                qp.RY(x * (w + 1) / n + layer, wires=w)
            for w in range(n - 1):
                qp.CNOT([w, w + 1])
        return qp.expval(qp.PauliZ(n - 1))

    t = time.perf_counter(); c(0.3); compile_ms = (time.perf_counter() - t) * 1e3
    return {"ok": True, "compile_ms": compile_ms, "exec_us": _median_us(c, 0.3, reps=10)}


def test_backline(name):
    from app import placement
    from app.circuit import make_encoded_decoded_circuit
    from app.decoders import DECODERS

    prog = make_encoded_decoded_circuit(placement.backline(DECODERS["hgp"], name))
    t = time.perf_counter(); z, x = prog(1); first_ms = (time.perf_counter() - t) * 1e3
    ok = abs(float(z) - 1) < 1e-9 and abs(float(x) - 1) < 1e-9
    return {"value": [float(z), float(x)], "expect": [1.0, 1.0], "ok": ok or name == "null.qubit",
            "first_call_ms": first_ms, "shot_us": _median_us(prog, 1, reps=10)}


TESTS = {"basic": test_basic, "mcm": test_mcm, "grad": test_grad, "shots": test_shots,
         "scale20": test_scale20, "backline": test_backline}


def _child(name, test, q):
    import os
    os.dup2(os.open(os.devnull, os.O_WRONLY), 2)  # silence linker warnings in the child
    try:
        q.put({"status": "ok", **TESTS[test](name)})
    except Exception as e:  # noqa: BLE001
        q.put({"status": "error", "ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"})


def probe(name, tests):
    res = {}
    for test in tests:
        q = mp.get_context("spawn").Queue()
        p = mp.get_context("spawn").Process(target=_child, args=(name, test, q))
        t = time.perf_counter()
        p.start(); p.join(TIMEOUT_S)
        if p.is_alive():
            p.kill(); p.join()
            r = {"status": "timeout", "ok": False}
        elif p.exitcode != 0 and q.empty():
            r = {"status": "crashed", "ok": False, "exitcode": p.exitcode}
        else:
            r = q.get()
        r["wall_s"] = round(time.perf_counter() - t, 2)
        res[test] = r
        print(f"  {name:<20} {test:<9} {'ok ' if r.get('ok') else 'BAD'} {json.dumps({k: v for k, v in r.items() if k not in ('ok',)})[:150]}", flush=True)
    return res


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    tests = [t for t in TESTS if not ("--skip-backline" in sys.argv and t == "backline")]
    for a in sys.argv[1:]:
        if a.startswith("--tests="):
            tests = a.split("=", 1)[1].split(",")
    devices = args or DEVICES
    out = {"host": {"machine": platform.machine(), "system": platform.system(), "mac_ver": platform.mac_ver()[0]},
           "devices": {d: probe(d, tests) for d in devices}}
    path = ROOT / "results" / "devices" / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(out, indent=2))
    print(f"\nwrote {path}")
