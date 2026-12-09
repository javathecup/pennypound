# Use case: what does a quantum magnet do?

A ring of N atomic spins (tiny magnets) in a sideways magnetic field: the transverse-field Ising
model, H = −Σ Z_i Z_(i+1) − h Σ X_i. It's the standard model of a quantum magnet and a building
block of how qubits interact. Two questions, answered by simulation and checked against exact physics:

1. **Quench:** the spins all point up and the field is switched on suddenly. How does the
   magnetisation of a spin evolve? (`circuits/usecase/ising_quench.py`: Trotterised time evolution)
2. **Phase transition:** above what field does the magnet lose its order? (`circuits/usecase/ising_adiabatic.py`:
   prepare the ground state by a slow ramp, then measure the correlation across the ring)

## Run it

```bash
scripts/lifecycle.sh usecase                 # everything below + the report, ~30 s (dry-run first: --dry-run)
penny inputs/usecase/quench_n20.toml         # one size
penny circuits/usecase/ising_quench.py 1.0 4.0 80 -o n=12      # your own: field, time, Trotter steps, spins
penny circuits/usecase/ising_adiabatic.py 0.5 160 0.25 -o n=12 # field, ramp steps, step size, spins
.venv/bin/python scripts/usecase_report.py   # tables from the latest runs -> results/usecase/report.md
penny tui                                    # or browse circuits/usecase and inputs/usecase interactively
```

## Sizes (varying complexity)

| Input | Spins = qubits | State size | Gates per call (max) | Simulator (`auto`) |
|---|---|---|---|---|
| `quench_n04` | 4 | 16 amplitudes | 640 | lightning.kokkos |
| `quench_n08` | 8 | 256 | 1,280 | lightning.kokkos |
| `quench_n12` / `phase_n12` | 12 | 4,096 | 1,920 / 3,852 | lightning.kokkos |
| `quench_n16` | 16 | 65,536 | 2,560 | lightning.kokkos |
| `quench_n20` | 20 | 1,048,576 | 3,200 | lightning.qubit |

## How results are checked

Every expectation in `inputs/usecase/` is an exact physics answer computed without any circuit
(`scripts/ising_exact.py`: scipy `expm_multiply` for the dynamics, `eigsh` for ground states), written
by `scripts/usecase_inputs.py`. Tolerances are the measured method error, not slack:

- quench: 0.01, which covers the Trotter error at dt = 0.05 (measured ≤ 0.0044).
- phase: 0.03 (8 spins, 80-step ramp) and 0.06 (12 spins, 160-step ramp), from the measured ramp error.
- Gate conventions are proven separately: the circuit equals a numpy replay of its own Trotter steps
  to 1e-14.
- A **negative fixture** (`scenarios/fixtures/usecase_fast_ramp.toml`: a ramp 4× too fast for 12
  spins) must fail. It does: 0.339 against the exact 0.984.

## What it found (2026-12-09, this Mac)

- **Size matters, and more so for longer times.** At t = 4, 4 spins give ⟨Z⟩ = +0.015, 8 spins
  +0.505 (a finite-size revival) and 16-20 spins +0.008. Every row is correct physics for its ring,
  but small rings aren't the magnet you care about.
- **The order melts around h ≈ 1** (the quantum phase transition), more sharply with more spins.
- **Preparing the ordered state gets harder with size:** the gap at the transition shrinks, so 12
  spins needed twice the ramp of 8. That's an algorithm property worth knowing before using hardware.
- **Cost:** ~0.5 ms per call up to 8 spins, then ~15× per 4 extra spins, reaching 1.08 s at 20.
  Memory doubles per spin: 30 spins = 16 GiB, the limit for this Mac.

## Why simulation, and an honest caveat

- The answers come from the Schrödinger equation. There's no data to learn them from; ML models of
  quantum systems are trained on, and checked against, simulations like these.
- **This particular model is classically solvable** (free fermions; tensor networks also handle 1D
  chains with hundreds of spins). That's why it's chosen: every answer here can be verified. The value
  of simulating the *circuits* is checking the *method* (time step, ramp speed, system size) at sizes
  you can verify, before applying it where you can't: 2D lattices, frustrated magnets and long-time
  dynamics, where classical shortcuts stop working and quantum hardware is aimed.
