# Catalyst devices on this Mac (Apple M5, macOS arm64)

Measured 2026-12-09 with Catalyst 0.16.0b1, PennyLane 0.46.0b1, Lightning 0.46.0b1. Every number
comes from `scripts/device_probe.py` (results in `results/devices/`), and every device ran the
same tests, each in its own process. The device list comes from Catalyst's
[supported devices](https://docs.pennylane.ai/projects/catalyst/en/latest/dev/devices.html) page,
which doesn't state platform support; this file does, for this machine.

## Recommendation

| Use | Device | Why |
|---|---|---|
| **Default for ≤ 16 qubits, incl. QEC/Backline** | **`lightning.kokkos`** | 4–24× less time per call than lightning.qubit at 8–14 qubits; demo 2's [[13,1,3]] shot over Backline 10.7 ms vs 13.6 ms (−21%); every feature tested works |
| ≥ 18 qubits, dense circuits | `lightning.qubit` | Faster from ~17 qubits up (22 qubits: 199 ms vs 285 ms); the device upstream's demos use |
| Compile checks, resource counts, transport timing | `null.qubit` | Compiles and runs everything, computes nothing (results are zeros) |

`device = "auto"` in a circuit or input file applies this rule (`app/placement.py: resolve_device`):
Kokkos when it's installed and the circuit has ≤ 16 wires, otherwise lightning.qubit.

## All nine documented devices

| Device | On this Mac | Result |
|---|---|---|
| `lightning.qubit` | ✔ installed (core) | All tests pass. Fixed ~3 ms per call, regardless of size up to ~14 qubits |
| `lightning.kokkos` | ✔ `pennylane-lightning-kokkos==0.46.0b1` (macOS arm64 wheel in the release) | All tests pass, including Backline. **Serial backend**: `OMP_NUM_THREADS` changes nothing (no OpenMP in Apple clang builds) |
| `null.qubit` | ✔ installed | Runs everything; values are zeros by design |
| `qrack.simulator` | ⚠ `pennylane-qrack 1.3.1` installs | Basic circuits, MCM, shots and parameter-shift work; **single precision** (3e-8 error); **no adjoint**; **fails the Backline QEC circuit** (`Observable ID not in device cache`). Not a fit |
| `braket.local.qubit` | ✘ plugin 1.36.1 installs, then fails | Every test fails under qjit: `BraketLocalQubitDevice has no attribute 'target_device'`, a plugin/PennyLane-beta mismatch. Not usable with this stack |
| `lightning.gpu` | ✘ impossible | Needs NVIDIA cuQuantum |
| `lightning.amdgpu` | ✘ impossible | Needs an AMD GPU (ROCm) |
| `braket.aws.qubit` | n/a | Cloud service (AWS account); not a host question |
| `oqc.cloud` | n/a | Cloud service (OQC account); not a host question |

## Measurements

Feature tests (all pass on lightning.qubit and lightning.kokkos):

| Test | What | lightning.qubit | lightning.kokkos | qrack | null |
|---|---|---|---|---|---|
| basic | qjit expval, 2 qubits | ✔ | ✔ | ✔ (3e-8 off) | runs |
| mcm | `catalyst.measure` | ✔ | ✔ | ✔ | runs |
| grad | `catalyst.grad`, adjoint | ✔ | ✔ | param-shift only | runs |
| shots | 1000-shot Bell sampling | ✔ | ✔ | ✔ | runs |
| backline | [[13,1,3]] round, hgp decoder over memcpy | ✔ 13.6 ms/shot | ✔ **10.7 ms/shot** | ✘ | n/a |

Execution time per call, a 4-layer RY + CNOT-chain circuit (`PROBE_N=n`), median:

| qubits | lightning.qubit | lightning.kokkos | faster |
|---|---|---|---|
| 8 | 3.6 ms | **0.15 ms** | kokkos 24× |
| 12 | 3.4 ms | **0.30 ms** | kokkos 11× |
| 14 | 3.7 ms | **0.89 ms** | kokkos 4× |
| 16 | 5.3 ms | **3.4 ms** | kokkos 1.5× |
| 18 | **11.5 ms** | 13.6 ms | qubit 1.2× |
| 20 | **40 ms** | 61 ms | qubit 1.5× |
| 22 | **199 ms** | 285 ms | qubit 1.4× |

Compile time is the same for both (~0.2–1 s for the samples, ~63 s for the QEC circuit); it's
Catalyst's cost, not the device's.

## Reproduce

```bash
uv pip install --python .venv/bin/python -r requirements/devices.txt   # kokkos + optax
.venv/bin/python scripts/device_probe.py                               # every installed device, all tests
.venv/bin/python scripts/device_probe.py lightning.kokkos --tests=scale20,basic
PROBE_N=18 .venv/bin/python scripts/device_probe.py lightning.qubit --tests=scale20
scripts/lifecycle.sh devices                                           # samples + QEC on both simulators
```

In the Linux container, Kokkos with real OpenMP threads is available by building the
`wheel-lightning-kokkos-openmp` target (`TARGET=wheel-lightning-kokkos-openmp scripts/docker.sh base`);
not measured yet.
