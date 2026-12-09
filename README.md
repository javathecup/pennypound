# **PennyLane + Catalyst + Backline** on a Macbook Pro

**Run quantum circuits as plain files, from your terminal, with error correction decoded live on your own machine.**

This project uses **PennyLane + Catalyst + Backline** to run quantum error correction (QEC) with low-latency classical decoding on CPUs, GPUs. pennypound is a small toolkit built on [PennyLane](https://pennylane.ai), [Catalyst](https://github.com/PennyLaneAI/catalyst) and [Backline](https://pennylane.ai/demos/backline). You write a circuit as a short Python file, describe the runs you want in a TOML file, and pennypound compiles it, runs it on a simulator, checks the answers, and saves the results. It works on an ordinary laptop (developed on an Apple Silicon Mac), and it also runs in a Linux container.

> **Status:** experimental. It tracks pre-release versions of PennyLane (v0.46.0b1) and Catalyst (0.16.0b1), so APIs may shift under it.

## What can it do?

- **Run circuits from files.** `penny circuits/quickstart/basic.py 0.7` compiles and runs a circuit, streams the logs, and prints a summary. Add `--expect` to check the result.
- **Quantum error correction with live decoding.** Backline lets a running quantum program send its error "fingerprint" (the *syndrome*) to a classical decoder and get a correction back mid-circuit. pennypound includes working examples using the Steane code and a [[13,1,3]] code with a native C decoder.
- **A worked physics example.** A ring of quantum spins (a "quantum magnet", the transverse-field Ising model) from 4 to 20 qubits, checked against the exact answer. [DEMO_MAGNET.md](DEMO_MAGNET.md) is a plain-language guided tour.
- **Know your machine's limits.** Simulating qubits on a classical computer gets exponentially expensive. pennypound measures your hardware, forecasts whether a run will fit, and stops with a clear report when a problem needs real quantum hardware instead.
- **An interactive terminal UI** (`penny tui`) to browse, run and inspect circuits, and an optional **HTTP API** (FastAPI).

## Quick start

Requirements: macOS on Apple Silicon (or Linux via Docker), [uv](https://docs.astral.sh/uv/), git and clang.

```bash
git clone <this repo> pennypound && cd pennypound
scripts/setup.sh            # creates .venv (Python 3.12) and installs the quantum stack; safe to re-run
scripts/install-cli.sh      # puts `pennypound` and its short alias `penny` on your PATH
scripts/lifecycle.sh dry    # ~3 s sanity check of every component, no compiling
```

Then run something:

```bash
penny circuits/quickstart/basic.py 0.7 --expect 0.0   # a two-qubit circuit
penny inputs/quickstart/basic.toml                    # the same circuit, driven by an input file
penny inputs/usecase/quench_n20.toml                  # a 20-spin quantum magnet
penny tui                                             # interactive UI
penny --help                                          # everything else
```

Each run writes its logs, results and hardware telemetry to `results/runs/<timestamp>-<name>/`.

## How a circuit file looks

```python
import pennylane as qp
from catalyst import qjit

NAME = "qs_basic"
PLACEMENT = {"device": "auto", "wires": 2}

def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(theta):
        qp.Hadamard(wires=0)
        qp.RX(theta, wires=1)
        qp.CNOT(wires=[0, 1])
        return qp.expval(qp.PauliZ(wires=1))
    return circuit
```

And an input file that runs it twice and checks the answers:

```toml
circuit = "../../circuits/quickstart/basic.py"
name = "qs-basic"

[[calls]]
args = [0.7]
expect = 0.0

[[calls]]
args = [2.1]
expect = 0.0
```

`penny new` scaffolds a new circuit file for you. With `device = "auto"`, pennypound picks the fastest simulator for the circuit's size.

## What's in the repo

| Path | What it is |
|---|---|
| `app/` | The pennypound package: CLI, runner, resource limits, hardware monitor, TUI, optional HTTP API |
| `circuits/`, `inputs/` | Example circuits and the input files that drive them (quickstart, error correction, quantum magnet) |
| `demos/` | Standalone Backline demos, including a native C decoder (`hgp_decoder.c`) and a latency benchmark |
| `decoderkit/` | Work in progress: tools for building and testing error-correction decoders on Apple Silicon ([README](decoderkit/README.md)) |
| `docs/` | Backline reference notes, simulator benchmarks, and the quantum-magnet use case |
| `scripts/` | Setup, health checks, end-to-end tests, Docker, demos |
| `scenarios/` | End-to-end test scenarios used by `scripts/lifecycle.sh` |

## Checking everything works

```bash
scripts/doctor.sh              # component checks
scripts/lifecycle.sh dry       # fast, no compiling
scripts/lifecycle.sh full      # runs everything for real
scripts/lifecycle.sh usecase   # the quantum-magnet experiments plus a report
scripts/docker.sh build && scripts/docker.sh run   # the Linux container (uses Colima on macOS)
```

## A note on claims

Everything here runs on classical simulators. The quantum-magnet model is one that classical computers can solve exactly, which is why it makes a good test: every result can be checked. Nothing in this project demonstrates a quantum advantage. The "quantum hardware" forecasts in resource reports are estimates built on stated assumptions, not measurements.

## Learn more

- [Backline demo](https://pennylane.ai/demos/backline) on pennylane.ai, the starting point for this project
- [Backline API docs](https://docs.pennylane.ai/en/latest/code/qp_backline.html) and [repo](https://github.com/PennyLaneAI/backline)
- [docs/backline-reference.md](docs/backline-reference.md): our working notes on the Backline API
- [DEMO_MAGNET.md](DEMO_MAGNET.md): a beginner-friendly tour of the quantum-magnet experiments

## License

pennypound is released under the [MIT License](LICENSE).

Third-party code keeps its own license: PennyLane, Catalyst, Lightning and Backline are Apache 2.0 projects from Xanadu, and the wheels bundled in `vendor/wheels/` (rich, urwid, pygments, markdown-it-py, mdurl) are distributed under their own licenses.
