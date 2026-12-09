---
name: pennypound
description: Run, test or extend the pennypound FastAPI service that wraps PennyLane + Catalyst + Backline. Use when adding a circuit/endpoint, running the server, checking the quantum stack, or wiring a new Backline setup.
---

# pennypound workflow

## Layout
`app/` is laid out in the order of Backline's demo 2 (`vendor/backline/demos/demo_2_remote_cpu_to_remote_gpu_triton.py`); each module's docstring shows the upstream lines it corresponds to.
1. `app/codes.py`: the [[13,1,3]] code (`Hx`, `Hz`, `LX`, `LZ`, `N`, `AUX`, `TAU`). The only copy; `demos/codes.py` re-exports it.
2. `app/decoders.py`: coprocessor functions (`DECODERS`: `hgp`, `steane`, `echo`), each a precompiled b1-ABI library. Replaces upstream's Triton `css_bp_decoder`.
3. `app/placement.py`: `controller()`, `coprocessor()`, `backline()` (memcpy, one process), `simulator()` (no Backline, the control). Replaces upstream's `REMOTE_*` placement.
4. `app/circuit.py`: upstream's circuit functions with the same names; `make_encoded_decoded_circuit(dev, decode=)`, `make_ghz`. `demos/qec_circuit.py` re-exports it.
5. `app/programs.py` (used by the API) and `app/jobs.py` (used by the CLI): the places that compile and run. `@lru_cache` builders + `run_qec`, `run_ghz`, `backline_status`, `versions`. Returns plain Python values, never jax arrays.
6. `app/main.py`: routes `/health`, `/setup`, `POST /circuits/qec`, `POST /circuits/ghz`; `RuntimeError` → 503. `app/models.py` holds the pydantic models, `app/obs.py` the logging.
- `vendor/backline`, `vendor/catalyst`: upstream clones for reference only. Never import from them.

## Everyday use: a file, its arguments, logs on screen
`scripts/install-cli.sh` puts `pennypound` and the short alias `penny` in `~/.local/bin`; they work from any directory. `pp` is taken by `/usr/bin/pp`.
```bash
penny circuits/quickstart/basic.py 0.7                     # run a circuit file; args go to the circuit (JSON-parsed)
penny circuits/quickstart/basic.py 0.7 --expect 0.0 -v     # check the result; -v = DEBUG for every component
penny circuits/qec13.py 1 -d lightning.kokkos --dry-run    # validate only
python circuits/quickstart/basic.py 0.7                    # circuit files run themselves (if __name__ == "__main__")
penny inputs/qec13.toml                                    # input files: several calls with expectations
penny show | logs [NAME] [--level INFO --component placement --native] | runs
penny tui                                                  # interactive: pick, set args/device, ^R run, live log, F2 runs, F3 doctor
```
- Logs go to stderr: rich colors plus a spinner while compiling on a terminal, plain otherwise (`--plain`, `PP_PLAIN=1`, `NO_COLOR`). Results go to stdout: a rich panel or a plain summary, or `--json`. `-q` shows warnings only. Log flags pass through the environment to isolated child processes.
- Results always land in `<repo>/results/runs/`, whatever the working directory.
- `app/ui.py` is the only module that imports rich. `app/tui.py` (urwid) runs every circuit as a CLI child process and streams its output, so a crash or hang can't freeze it. It reads circuit files with `ast` and never imports them. Test it with `scripts/tui_smoke.py` (drives it in a pty); it's a step in `scenarios/full.toml`.
- `rich` and `urwid` are pinned in `requirements/tui.txt` and **vendored** in `vendor/wheels/` (committed; for macOS arm64 and Linux aarch64). Install offline with `uv pip install -r requirements/tui.txt`, and refresh with `scripts/vendor-wheels.sh`.

## CLI: circuits as files (`pennypound`, or `python -m app`)
- **Circuit file** (`circuits/*.py`): defines `NAME`, `PLACEMENT` (defaults: `backline`, `decoder`, `device`, `wires`, `qec_code`) and `program(dev, **options)`, which returns a qjit-compiled callable. Use the pieces from `app/circuit.py`.
- **Input file** (`inputs/*.toml` or `.json`): `circuit = "../circuits/x.py"` (relative to the input file), optional `name`, `[placement]` and `[options]` overrides, and `[[calls]]` entries with `label`, `args` and an optional `expect` (tolerance 1e-6).
- **Run directory**: `results/runs/<stamp>-<name>/` holds `input.toml`, `circuit.py` (copies), `result.json` (placement, options, versions, host, per-call results and checks, timings) and `log.jsonl`. Each run also appends one line to `results/runs/index.jsonl`.
```bash
pennypound run inputs/qec13.toml inputs/qec13_control.toml   # exit 0 only if every expect matched
pennypound run inputs/qec13.toml --no-backline --option decode=false --repeat 5
pennypound run inputs/*.toml --dry-run      # validate files and print the plan, no compile
pennypound new mycircuit                    # scaffold circuits/mycircuit.py + inputs/mycircuit.toml
pennypound list | runs --last 10 | info | serve --port 8000   # serve needs the api extra
```
- Catalyst compiles on the **first call** of a new program (~60 s for qec13 on the Mac, ~38 s in the container). Later calls in the same process reuse it.

## Understanding and testing the system (start here when something's unclear or broken)
| Script | What it does | Time |
|---|---|---|
| `scripts/doctor.sh [--container] [--only abi]` | 12 component checks, never compiles: python, stack, source tag, compiler, memcpy transport, decoder libs, **decoder ABI** (each library called through the real 16-byte frame on every single-qubit error), simulator, Backline construction, input files, API, Docker | ~1 s |
| `scripts/lifecycle.sh dry` | every scenario in dry-run form: validates files, placements, decoders, call signatures, containers. **Run this first after any change.** | ~3 s |
| `scripts/lifecycle.sh smoke \| full \| container \| all` | real end-to-end scenarios (`all` = dry-run gate, then everything) | smoke ~2 s, full ~2.5 min, container ~2 min |
| `scripts/debug.sh inputs/X.toml [--no-ir] [--dry-run]` | one run with every component at DEBUG, Catalyst's compile stages and the kept IR, all in `results/debug/<stamp>-X/` | one compile |
| `pennypound run X.toml --dry-run` | validate one input: options fit `program()`, placement builds, args fit the circuit; exit 1 if not | <1 s |

- **Debug logs per component:** `--debug` (all) or `--debug decoders,placement`, or env `PP_DEBUG`. List components with `pennypound doctor --components` (cli, jobs, programs, decoders, placement, circuit, doctor, lifecycle, api). Catalyst internals: `PP_CATALYST_VERBOSE=1`, `PP_CATALYST_LOG=path`, `PP_KEEP_IR=1`. `scripts/docker.sh` passes all of these into the container.
- **Scenarios** (`scenarios/*.toml`): ordered `[[steps]]` of kind `doctor`, `validate`, `run` (`expect = "pass"|"fail"`), `artifacts`, `api`, `container` (args to `scripts/docker.sh`), `shell`. `scenarios/fixtures/` holds negative cases: inputs that *must* fail, proving the checks can catch a wrong result. Reports go to `results/lifecycle/<stamp>-<name>[-dry]/report.json` with `log.jsonl` and `runs/`.
- Dry-run caveat: a program with no arguments or a `qec_code` placement compiles as soon as it's built, so its dry run stops after the placement check and says so.

## Use case: quantum magnet study (`docs/usecase-quantum-magnet.md`)
- Circuits: `circuits/usecase/ising_quench.py` (Trotter time evolution after a field quench) and `ising_adiabatic.py` (ground state by slow ramp, then order across the ring). Size comes from option `n`. Circuits whose size depends on an option define `wires(**options)`, so `device="auto"` sees the real size.
- Inputs `inputs/usecase/` (4-20 spins) are **generated** by `scripts/usecase_inputs.py` from exact physics (`scripts/ising_exact.py`: scipy expm_multiply / eigsh), with per-call `tol` = measured method error. Never hand-edit the expectations; change parameters and regenerate (~1 min, dominated by the 20-spin exact solve).
- `scripts/lifecycle.sh usecase` runs: doctor → validate → quench 4-12 → quench 16-20 → phase 8/12 → negative (too-fast ramp must fail) → artifacts → report. `scripts/usecase_report.py` writes `results/usecase/report.md`.
- Honesty rule for this use case: the 1D TFIM is classically solvable (free fermions, tensor networks). Say so; the value is verifying methods where answers are checkable. Don't claim "only quantum hardware can do this" for this model.
- Inputs and the CLI support `tol` per call (`--tol` with `--expect`), and results record it.

- **Demo:** `DEMO_MAGNET.md` (repo root) has experiment sets A–F with commands, intent, goals and measured results. Run them with `scripts/magnet.py <experiment>`: each one prints a table plus an insight box and saves `results/magnet/<exp>-<stamp>/{table.csv,summary.md,runs/}`. `scripts/demo_magnet.sh [--no-pause] [--from D1] [--list]` is the guided tour.

## Classical limits and QUANTUM-REQUIRED.txt (`app/limits.py`)
- Limits: `--max-wires N`, `--mem-budget-gb GB` (default 50% RAM → 29 qubits here), `--max-call-s S` (default 300), or the `PP_MAX_*` env vars. They're inherited by isolated runs, the container and the TUI ("limit s" field), and lifecycle steps can set them per step with `limits = {...}`.
- **Preflight:** exact memory (2^n × 16 B × 2 workspace), plus a time forecast. The forecast is per-gate time fitted from this machine's earlier `result.json` runs of the same circuit file, times the circuit's `resources(*args, **options)` gate count. **In flight:** measured call time.
- **On a hit:** status `quantum-required`, exit code 3, a CLI panel or TUI dialog, and `QUANTUM-REQUIRED.txt` (run folder plus `results/`). It has (1) telemetry, (2) a classical forecast (this Mac, a 1 TB server, a 1 PB cluster, a ~10 PB supercomputer), (3) a theoretical QPU forecast: noisy fidelity and time, and surface-code distance, physical qubits and time. Assumptions live in `QPU` in `app/limits.py`.
- Give new circuits a `resources()` hook so forecasts work; without one, only memory and measured time are checked.
- `app/hardware.py`: `profile()` gives specs plus a ~0.4 s self-benchmark (memory bandwidth, float64 GFLOP/s), cached in `results/hardware.json` for a day. Also `live()` (load, memory in use), `proc(pid)` (RSS and CPU% of a process group), `capacity()` (per-qubit memory and the best possible gate time = 2 × state / bandwidth). macOS uses sysctl and system_profiler; Linux uses /proc.
- **In-run measurement** (`limits.calibrate`): after a preflight stop, the same call is measured at the largest sizes that fit (budget `PP_CALIBRATE_S`, default 30 s; `PP_CALIBRATE=0` skips it). The report's forecasts, constraint table and per-size table are extrapolated from those points, and `result.json` keeps them under `measured_in_run`. If the measured results agree across sizes, the report says the smaller size already answers the question.
- **Report contents:** a parameter table from the circuit's optional `explain(*args, **options)` hook (name, value, meaning, derived values like dt), and a constraint table (limit, source, needs, condition, ✓/✗).
- **Report destinations:** run folder always. `results/QUANTUM-REQUIRED.txt` (latest) and `results/quantum-required/<stamp>-<name>.txt` (archive) only for real runs: lifecycle scenarios and `tui_smoke.py` set `PP_REPORT_LATEST=0` (and `PP_CALIBRATE=0`) so tests never overwrite the user's report.
- `pennypound capacity FILE ARGS -o n=N [--json]` gives the guard's estimate without running (exit 3 if it would stop). `pennypound machine` shows the hardware profile and what fits.
- The report (`QUANTUM-REQUIRED.txt` + `.json`) is written for learners: in one minute → this computer → what you asked → why it stopped (limits explained) → completed (history + checks + growth chart) → can't do (per size: memory, forecast, best possible, verdict) → quantum needs (terms explained) → caveats → next steps → glossary.
- TUI: a "will it fit?" box under the run form (debounced `capacity --json` child), F4 machine tab (live meters, refreshing every 2 s), live RSS and CPU% of the running simulation in the status bar, chip and RAM in the header. `scripts/tui_smoke.py [--quantum]` checks all of it in a pty.
- `--dry-run` applies the guard too, reporting "would stop" or "within limits" with the forecast.

## Watching the hardware (`app/monitor.py`, `scripts/push.sh`)
- Every CLI run starts a `Monitor` (on by default; `--no-monitor`, `--sample-s`). Every 0.5 s it samples CPU% and RSS of this process and all its children (`ps -A`, walking the process tree), plus system memory and load. `jobs.run_job` publishes per-call progress through `monitor.PROGRESS`: label, qubits, gates, forecast; and after each call, its time and effective bandwidth = gates × 2 × 16 B × 2^n / time.
- **On a terminal:** a rich Live panel (cores, memory, bandwidth, call progress and ETA, per-worker rows). **Off a terminal:** a `telemetry` log line every 5 s. **Always:** `telemetry-*.jsonl`, `result.json["telemetry"]`, and a "what this computer did" summary (to stderr with `--json`).
- `hardware.profile()` measures bandwidth on one core (`memory_bandwidth_gbs`, ~107 GB/s here) and on all cores (`memory_bandwidth_all_gbs`, ~133 GB/s). Compare single runs to the first and parallel workers to the second.
- The simulators are single-threaded on macOS. `magnet.py push --sizes --workers --stop-after-s --max-mem-gb` (or `scripts/push.sh one N|quick|big|max`) climbs sizes with N parallel isolated workers. Measured: 26 qubits × 4 workers = 4.0 cores, 8.75 GiB, 121 GB/s (91% of all-core), 1.7× throughput, so memory bandwidth is the bottleneck.

## Catalyst samples, devices and process middleware
- **Samples** (`circuits/quickstart/*.py` + `inputs/quickstart/*.toml`), one per Catalyst quick-start feature, all device-agnostic (`device = "auto"`): `basic` (JIT), `dynamic_wires`, `control_flow` (for_loop/while_loop/cond), `mid_circuit` (`catalyst.measure`), `gradients` (+ `gradients_param_shift`), `aot` (type hints; `COMPILES_ON_BUILD = True`), `optimize` (Optax + grad + fori_loop), `jax_interop` (jax.jit/grad/vmap). Expectations were checked against uncompiled PennyLane in float64. In b1, mid-circuit measurement in plain `@qjit` code is `catalyst.measure`; Backline circuits use `qp.measure` with `capture=True`.
- **Devices** (`docs/catalyst-devices.md`, measured): `lightning.kokkos` is the best fit up to 16 qubits and for Backline QEC (−21% per shot; serial backend on macOS, so thread count doesn't matter). `lightning.qubit` is better from ~18 qubits. `null.qubit` is for compile and timing checks. qrack and braket.local don't fit this stack. `device = "auto"` applies the rule. Probe with `scripts/device_probe.py [device] [--tests=...]` (`PROBE_N` sets the qubit count).
- **Runtime middleware** (`app/runtime.py`): `pennypound run ... --isolate` runs each input in its own spawned process, so a crash becomes a failed run with the signal name. `--timeout S` kills hung runs. `--jobs N` runs inputs in parallel processes (default: P-cores via `runtime.default_workers()`). Native stderr (fd 2: linker, C++) is captured per run into `native_stderr.log`, classified (known-harmless `ld: warning` vs other) and summarized in `result.json`. Unknown lines log as WARNING. Runs also record `build_ms`, `first_call_ms` (includes JIT compile) and `steady_ms_p50`.
- **Scenarios:** `middleware` (parallel isolated compiles, a contained SIGABRT, an 8 s timeout kill, caller still healthy) and `devices` (samples on qubit and kokkos, QEC on kokkos). Crash and hang fixtures live in `scenarios/fixtures/unsafe/`. Never validate or run them in-process; use `skip_validate_in_dry_run`.

## Dependencies are layered
- `requirements/devices.txt`: lightning.kokkos + optax, optional and measured best fit.
- `requirements/core.txt`: Catalyst + Lightning, needed everywhere. `requirements/api.txt`: FastAPI, optional. `requirements/mac.txt`: MLX. `requirements.txt` pulls in all of them plus `-e ./vendor/pennylane -e .` for the Mac.
- `pyproject.toml`: package `pennypound` (module `app`), extras `[api]` and `[mac]`, console script `pennypound`. `import app` loads no PennyLane; only `main.py` and `models.py` need the api extra.

## Linux container (Colima on this Mac)
```bash
colima start                       # Docker runtime; no root on the Mac side
scripts/docker.sh base             # once, ~20 min: ./pennylane-lightning target wheel-lightning-qubit, pinned to v0.46.0b1
scripts/docker.sh build            # seconds: adds Catalyst's Linux wheel, gcc, libhgp_decoder.so, the CLI
scripts/docker.sh info             # stack + decoders inside Linux
scripts/docker.sh run inputs/qec13.toml   # mounts circuits/, inputs/, results/; same run dirs as local
```
- `TARGET=wheel-lightning-kokkos-openmp` selects the Kokkos OpenMP simulator. The CUDA and ROCm targets can't build on a Mac.
- Never build the lightning Dockerfile without `LIGHTNING_VERSION`/`PENNYLANE_VERSION`: its default is `main` (`pennylane2`), which doesn't match the Catalyst b1 wheel.
- `PP_DECODER_DIR` sets where `libhgp_decoder.{dylib,so}` is found (default `demos/`; `/opt/pennypound/lib` in the container).

## Commands
```bash
source .venv/bin/activate
uvicorn app.main:app --reload            # http://127.0.0.1:8000/docs
curl -s localhost:8000/health
curl -s localhost:8000/setup                       # the working parts, as configured
curl -s -X POST localhost:8000/circuits/qec -H 'content-type: application/json' \
  -d '{"errors":"IXYZ","decode":true}'             # demo 2; ~60 s first call (compile)
curl -s -X POST localhost:8000/circuits/ghz -H 'content-type: application/json' \
  -d '{"n_qubits":3,"shots":10,"backend":"lightning"}'
```
Quick check without a server (`TestClient` needs `httpx2`, which isn't installed):
```bash
.venv/bin/python -c "from app.main import ghz; from app.models import GHZRequest; print(ghz(GHZRequest()).counts)"
```

## Adding a circuit
1. Put the gates in `circuit.py` (a `make_*` factory taking `dev`), then a `@lru_cache` builder plus a `run_*` function in `programs.py`, following `qec_program`/`run_qec`. Build devices only through `placement.py`.
2. Add the request and result models in `models.py`, with `Field` bounds on qubits and shots.
3. Add a route in `main.py`.
4. Smoke-test with the one-liner above.

## Backends
- `lightning`: `lightning.qubit` compiled with Catalyst. Works from the wheels.
- `backline`: Backline demo 1 (null.qubit controller, CPU Steane coprocessor, memcpy, `qec_code="steane"`). It uses the Steane dylib from the Catalyst wheel, or from `$CATALYST_ROOT` if that's set. null.qubit returns all zeros by design.

## Repeatable e2e testing (prefer this over ad-hoc runs)
- `scripts/e2e.sh <preset> [flags]`: presets are `quick` (C only, about 70 s), `full` (ABCR, about 2.5 min), `repeat N` (compile once, run N times), `rtt` (seconds) and `control`.
- Flags pass through to `demos/e2e.py --help`: `--stages ABCR --errors IXYZ --runs --reps --rtt-rounds --rtt-samples --decoder --decoder-symbol --device --max-rtt-ns --max-shot-us --fail-fast --log-level --log-json`.
- `scripts/soak.sh N [preset] [flags]`: N fresh processes, each paying compile and session setup. Ends with a summary.
- `scripts/summarize.py [--prefix ID] [--last N]`: aggregates `demos/results/e2e/runs.jsonl`.
- Exit code 0 means every check passed. Stage B is the control: X, Y and Z must *break* the stabilizers, which proves the check can fail.
- Logging lives in `app/obs.py` (`setup`, `get(component)`, `span`). Use `log.info("msg", key=val)` for structured fields. Env vars: `PP_LOG_LEVEL`, `PP_LOG_JSON`, `PP_RUN_ID`, `NO_COLOR`.

## Demos and benchmarks (`demos/`)
- `python showcase.py`: **the main proof.** (A) circuit specs → (B) Catalyst compile and Lightning simulation with no decoding (errors stay uncorrected) → (C) the same circuit with Backline decoding live (errors fixed), plus timing. Writes `results/showcase.json` and `results/circuit.txt`. Takes about 2.5 min, mostly the two compiles.
- `qec_circuit.py`, `codes.py`: shims re-exporting `app/circuit.py` and `app/codes.py`. `make_program(dev, correct=True|False)` still works.
- `python demo2_local.py`: the [[13,1,3]] code with a native decoder over memcpy. Expect (1.0, 1.0) for I/X/Y/Z. Compiling takes about 67 s.
- `python bench_rtt.py`: memcpy round-trip time measured with the echo coprocessor.
- Custom decoder: write C against the b1 ABI (see CLAUDE.md), then build it with `clang -O3 -mcpu=native -shared -fPIC`, following `hgp_decoder.c`. Test it through ctypes before wiring it into a circuit.

## Gotchas
- The first request per config compiles the circuit (seconds). Later requests hit the cache.
- The `ld: ... built for newer macOS` warning during compile is harmless.
- Backline programs need `qjit(capture=True)` and `mcm_method="one-shot"`, and measure with `qp.measure`.
