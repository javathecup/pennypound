# Demo: what does a quantum magnet do?

### Picture a ring of tiny compass needles

Imagine eight tiny compass needles sitting in a circle. Each one would like to point the same way
as its neighbours, the way people in a crowd drift into facing the same direction. Now blow a steady
wind across the whole circle from the side. The wind pushes every needle sideways, away from its
neighbours.

So there's a tug-of-war. Neighbours pulling each other into line, or the wind pushing everyone
sideways. With a gentle wind, the needles stay lined up: the ring is "magnetised". With a strong
wind, the order falls apart. Somewhere in between there's a tipping point.

That's a **quantum magnet**. The needles are atoms' **spins**, and the wind is a **magnetic field**.
The "quantum" part is what makes it interesting:

- A spin doesn't have to choose up *or* down. It can be in a blend of both at once.
- Neighbouring spins become **linked** (physicists say *entangled*): what one does depends on what the
  others do, so you can't describe them one at a time. You have to keep track of **every combination
  of every spin at once**.

### Why this is a useful mental model

- **A qubit is a spin.** The basic unit of a quantum computer behaves just like one of these needles,
  and a quantum computer is basically a ring (or grid) of them that you can steer. Learn how spins
  behave and you've learned how a quantum computer's insides behave.
- **It's what quantum computers are for.** Their most promising job is predicting how nature's
  quantum parts behave: magnetic materials, superconductors, molecules for chemistry and batteries.
  A ring of spins is the simplest real example of that kind of problem.
- **It has a tipping point** (a *phase transition*) and **ripples that spread** after a sudden change.
  Those are the two behaviours this demo measures, and they're easy to picture.

### Why simulate first? Proving out the experiment

Think of a flight simulator, or a wind tunnel for a new aeroplane. You test the design where crashes
are free and you can check the answers, before you fly the real thing.

Here, the "real thing" is a quantum computer: scarce, expensive to use, and noisy. Before running on
one, you want to know:

- **How fine-grained the steps must be.** The computer moves time forward in small steps. Too coarse
  and the answer drifts. *(Experiment B1 measures this.)*
- **How many spins the question needs.** Too few and you get a confident but wrong answer, because a
  small ring "feels" its own edges. *(C1)*
- **How slowly to set things up.** Rush the preparation and the system ends up in the wrong state.
  *(D1)*
- **That a wrong answer would actually be caught.** *(B2: one step is designed to fail.)*

The simulator can answer all of these, **because at small sizes we can also work out the exact right
answer and compare**. Every number in this demo is checked that way. That's what "proving out" means:
you build trust in the *method* where you can check it, so you can trust it where you can't.

### What can a quantum computer do that a laptop or GPU can't?

Remember "keep track of every combination of every spin at once"? That's the catch. Each spin you add
**doubles** the amount a normal computer has to store and compute:

| Spins | Numbers a normal computer must track | Fits in… |
|---|---|---|
| 10 | about a thousand | anything |
| 20 | about a million | a phone (this demo goes this far) |
| 30 | about a billion | a 32 GB laptop, just (the limit on this Mac) |
| 40 | about a trillion | a room-sized cluster |
| 50 | about a quadrillion | more memory than today's biggest supercomputers |

A quantum computer doesn't store that list. **Its qubits *are* the spins**, so 50 qubits simply hold
the state of 50 spins. Adding one more qubit is one more qubit, not double the memory. That's the
real advantage: for problems that are about many linked quantum parts, it sidesteps the doubling
wall that stops every normal computer, CPU or GPU alike.

This demo shows you that wall on your own machine. Ask for a ring too big for the laptop and the
system stops, then writes a `QUANTUM-REQUIRED.txt` report. The report says how far the laptop got, what the
next size would cost, and what a quantum computer would need instead *(experiment E3)*.

```mermaid
flowchart LR
    Q(["You ask for<br/>N spins"]) --> M{"Fits in<br/>memory?"}
    M -- yes --> T{"Done<br/>in time?"}
    T -- yes --> RUN["Run it"] --> W{"Still on<br/>time?"}
    W -- yes --> ANS(["✓ Checked<br/>answer"])
    M -- no --> STOP
    T -- no --> STOP
    W -- no --> STOP
    STOP["Stop early"] --> R[("QUANTUM-REQUIRED.txt<br/>how far it got ·<br/>next size's cost ·<br/>quantum needs")]

    classDef ask fill:#e8f1fb,stroke:#1f77b4,color:#0b3a66
    classDef check fill:#ffffff,stroke:#555,color:#111
    classDef ok fill:#eaf6ea,stroke:#2ca02c,color:#145214
    classDef stop fill:#fff3cd,stroke:#b8860b,color:#5c4400
    classDef report fill:#2b2d42,stroke:#2b2d42,color:#ffffff
    class Q ask
    class M,T,W check
    class RUN,ANS ok
    class STOP stop
    class R report
```

| The check | In plain words |
|---|---|
| **Fits in memory?** | Every extra spin doubles the memory needed. Is there room on this laptop? |
| **Done in time?** | Based on how long this laptop took for smaller rings, will this one finish within the time limit? |
| **Still on time?** | While it runs, is each step still finishing within the limit? |
| **Stop early** | Instead of grinding for hours, stop and explain why, in `QUANTUM-REQUIRED.txt`. |

*A real example from this Mac: asking for 26 spins with a 30-second limit. Memory was fine (2 GB),
but earlier runs at 20 and 22 spins forecast about 1¼ minutes, so it stopped before starting. The
report says the laptop got to 22 spins, that 29 is the most its memory can hold, and that an
error-corrected quantum computer would need about 4,200 physical qubits for the same job.*

**Two honest caveats:**

- It isn't "faster at everything". It wins on problems shaped like this one, not on spreadsheets or
  video.
- Some problems have clever shortcuts. The particular ring in this demo is one of them: in 1D,
  mathematicians can solve it exactly, which is exactly why we can check every answer here. The
  payoff is in the cases without shortcuts (2D materials, long-running behaviour), which is where
  today's research aims.

And today's quantum computers make mistakes, which is why the rest of this project
(`decoderkit/`, Backline) is about **error correction**: catching and fixing those mistakes while
the computation runs.

### Your learning path

```mermaid
flowchart LR
    L1["<b>1 · Watch it run</b><br/>5 min<br/>scripts/demo_magnet.sh"]
    L2["<b>2 · Get oriented</b><br/>15 min · Set A<br/>run one circuit, read its log"]
    L3["<b>3 · Learn to trust it</b><br/>20 min · Sets B and C<br/>step size, ring size"]
    L4["<b>4 · Find the tipping point</b><br/>20 min · Set D<br/>map the phase transition"]
    L5["<b>5 · Feel the wall</b><br/>10 min · Set E<br/>QUANTUM-REQUIRED.txt"]
    L6["<b>6 · Make it yours</b><br/>Set F<br/>your own questions and circuits"]
    L1 --> L2 --> L3 --> L4 --> L5 --> L6
```

| If you want to… | Do this |
|---|---|
| See it work before reading anything | `scripts/demo_magnet.sh` (press Enter between steps) |
| Understand one run end to end | Set A below |
| Get the big idea in one picture | The Overview just below |
| Go deep | Sets B to F, in order: each one builds on the last |

**A few words you'll meet:**
- **spin, qubit:** one of the needles.
- **field (h):** the sideways wind.
- **circuit:** the recipe of steps a quantum computer (or simulator) follows.
- **time step / Trotter step:** how finely time is chopped.
- **ramp:** setting things up slowly.
- **exact:** the right answer, worked out another way, to check against.
- **✓ / ✗:** matches / doesn't match.

---

## Overview

*The technical version of the story: the whole demo on one page, with the numbers measured on this
Mac.* Each experiment set measures one thing, every point is checked against exact physics, and
the findings combine into a method you can trust beyond the sizes that can be checked.

```mermaid
flowchart LR
    REF[("exact physics<br/>scipy, no circuit<br/>scripts/ising_exact.py")]:::ref

    subgraph M["① trust the method"]
        direction TB
        B1["<b>B1 · time step</b><br/>error ÷4 per halved step<br/>dt = 0.05 → error 0.0006"]:::exp
        B2["<b>B2 · checks can fail</b><br/>too-fast ramp: 0.339 vs 0.984<br/>→ ✗ caught"]:::exp
    end
    subgraph S["② choose the size"]
        direction TB
        C1["<b>C1 · spins needed</b><br/>t ≤ 1: 4 · t = 2: 8<br/>t = 3: 12 · t = 4: 16"]:::exp
        C2["<b>C2 · dynamics</b><br/>h = 0.5 stays ordered (+0.81)<br/>h ≥ 1 order lost (≈ 0)"]:::exp
    end
    subgraph P["③ prepare the state"]
        direction TB
        D1["<b>D1 · ramp speed</b><br/>8 → 80 · 12 → 160 · 16 → 320 steps<br/>doubles every 4 spins"]:::exp
        D1 ~~~ D2
        D2["<b>D2 · phase diagram</b><br/>order collapses near h ≈ 1<br/>✗ at h ≤ 0.125"]:::bad
        D3["<b>D3 · refine</b><br/>ramps ×2 → 34 / 34 ✓"]:::exp
    end
    subgraph C["④ count the cost"]
        direction TB
        E1["<b>E1 · per spin</b><br/>×2 time, ×2 memory<br/>22 spins: 3.5 s · wall ≈ 30 spins"]:::exp
        E2["<b>E2 · simulators</b><br/>agree to 1e-15<br/>kokkos ≤ 16 · qubit above"]:::exp
        E3["<b>E3 · the guard</b><br/>26 spins: forecast 1.25 min > 30 s limit<br/>→ stop · QUANTUM-REQUIRED.txt"]:::warn
    end

    REF -. "every point checked<br/>(✓ within tol)" .-> M & S & P
    D2 -- "insight: ramp too fast<br/>at weak field" --> D3

    M --> T1(["method error<br/>measured & controlled"]):::find
    S --> T2(["the question<br/>sets the size"]):::find
    P --> T3(["preparation cost<br/>grows with size"]):::find
    C --> T4(["brute force<br/>hits a wall"]):::find

    T1 & T2 & T3 --> V{{"validated method<br/>dt · ramp · spins"}}:::goal
    T4 -- "why hardware" --> HW
    E3 -. "report: telemetry +<br/>quantum forecast" .-> HW
    V --> HW["<b>run where nothing can check it</b><br/>quantum hardware · 2D · long times"]:::hw

    classDef ref fill:#e8f1fb,stroke:#1f77b4,color:#0b3a66
    classDef exp fill:#ffffff,stroke:#555,color:#111
    classDef bad fill:#fdecea,stroke:#d62728,color:#7a1212
    classDef find fill:#eaf6ea,stroke:#2ca02c,color:#145214
    classDef goal fill:#fff3cd,stroke:#b8860b,color:#5c4400
    classDef warn fill:#fff8e1,stroke:#e0a800,color:#5c4400
    classDef hw fill:#2b2d42,stroke:#2b2d42,color:#ffffff
    style M fill:#fafafa,stroke:#bbb
    style S fill:#fafafa,stroke:#bbb
    style P fill:#fafafa,stroke:#bbb
    style C fill:#fafafa,stroke:#bbb
```

*Blue: the independent exact reference. Red: the step that fails on purpose, then gets fixed. Green: what each set establishes. Every set runs the same loop: measure → compare with exact → if ✗, the insight names the cause → fix (smaller dt, slower ramp, more spins) → re-measure.*

| Step | What you measured | What it means |
|---|---|---|
| B1 | Error falls 4× per halved time step | Method error is measurable and controllable |
| B2 | A too-fast ramp fails | The checks can catch a wrong answer, so ✓ means something |
| C1 | 4 spins are enough to t = 1; t = 4 needs 16 | The question sets the simulation size |
| C2, D2 | Order survives below h ≈ 1 and melts above | The phase transition, seen two ways |
| D1, D3 | Ramp doubles every 4 spins (80 → 160 → 320); failures fixed by slower ramps | Preparation cost grows with size, and you can find and fix where the method breaks |
| E1 | 2× time and memory per spin; ~30-spin wall on this Mac | Brute-force simulation can't scale to the interesting sizes |
| E3 | 26 spins stopped before starting (forecast 1.25 min > 30 s); report: got to 22, ~4,200 physical qubits on error-corrected hardware | The system knows where its wall is, and says what crossing it would take |

**Conclusion:** simulation is where you prove a method (step size, ramp speed, system size) against
exact answers, before running the same circuit on hardware at sizes nothing can check.

**Honest caveat:** this 1D model is special. It's exactly solvable (free fermions), and
tensor-network methods simulate 1D chains with hundreds of spins. That's *why* it's the demo: every
answer can be checked. The same methods applied to 2D lattices, frustrated magnets or long-time
dynamics lose those classical shortcuts, which is where quantum hardware is aimed. A machine-learning
model can't replace this: it would need training data from exactly these simulations, and C1 shows a
model trained on small rings would learn the wrong physics.

---

## The system and the questions

**The system.** A ring of N spins (tiny magnets) in a sideways magnetic field h: the transverse-field
Ising model, H = −Σ Z_i Z_(i+1) − h Σ X_i. It's the textbook quantum magnet and a building block of
how qubits interact. One qubit per spin.

**The two questions.**
1. *Quench:* all spins point up, then the field is switched on. How does the magnetisation evolve?
2. *Phase transition:* above what field does the magnet lose its order?

```mermaid
block-beta
  columns 4
  F["sideways magnetic field h, acting on every spin"]:4
  S0(("↑ 0")) S1(("↑ 1")) S2(("↑ 2")) S3(("↑ 3"))
  S7(("↑ 7")) S6(("↑ 6")) S5(("↑ 5")) S4(("↑ 4"))
  S0 --- S1
  S1 --- S2
  S2 --- S3
  S3 --- S4
  S4 --- S5
  S5 --- S6
  S6 --- S7
  S7 --- S0
  style F fill:#fff3cd,stroke:#b8860b,color:#5c4400
```
*An 8-spin ring (spin 7 is coupled back to spin 0). Neighbours want to align (the coupling, −Z_i Z_(i+1)); the field pushes every spin
sideways (−h X_i). Who wins depends on h, and quantum mechanics decides how it plays out.*

**Where you end up** (the insight chain, built one experiment at a time):
> A simulation is only as good as its **method** (time step, preparation speed) and its **size**
> (enough spins for the question). Both can be measured and checked here, at sizes where exact
> answers exist. The cost of brute-force simulation doubles with every spin, so this is how you
> validate a method before running it where you can't check it: on quantum hardware.

```mermaid
flowchart LR
    A["A · get oriented<br/>doctor · dry run · first run · logs"] --> B["B · trust the method<br/>time step · checks can fail"]
    B --> C["C · choose the size<br/>spins needed · time series"]
    C --> D["D · map the transition<br/>ramp speed · phase diagram · refine"]
    D --> E["E · count the cost<br/>per spin · per simulator"]
    E --> F["F · make it yours<br/>lifecycle · your parameters · your circuit"]
    D -. "✗ points → slower ramp" .-> D
```

---

## The 60-second version

```bash
scripts/demo_magnet.sh --no-pause            # the whole guided tour, unattended (~3 min)
scripts/lifecycle.sh usecase                 # the study as one checked lifecycle (~30 s)
cat results/usecase/report.md                # what it found
```

Or step through it yourself with the experiment sets below. `scripts/demo_magnet.sh` runs the same
steps with pauses: `--list` shows them, and `--from D1` starts at a step.

---

## Supporting files

| File | What it is |
|---|---|
| `circuits/usecase/ising_quench.py` | Circuit: spins start up, field switched on, Trotterised time evolution. Args `h t steps`, option `n` (spins). Returns ⟨Z0⟩, ⟨Z0 Z1⟩ |
| `circuits/usecase/ising_adiabatic.py` | Circuit: slow ramp into the ground state, then order across the ring. Args `h steps dt`, option `n`. Returns ⟨Z0 Z_(n/2)⟩ |
| `scripts/ising_exact.py` | Exact physics with no circuit (scipy): the reference every result is checked against |
| `scripts/magnet.py` | The experiments: sweep a parameter, check every point, print a table plus an insight, save CSV and Markdown |
| `scripts/demo_magnet.sh` | Guided tour of the steps below |
| `scripts/usecase_inputs.py` | Writes `inputs/usecase/*.toml` from exact physics (regenerate, don't hand-edit) |
| `scripts/usecase_report.py` | Turns the study runs into `results/usecase/report.md` |
| `inputs/usecase/quench_n04 … n20.toml`, `phase_n08/n12.toml` | Checked study inputs, 4 → 20 spins |
| `scenarios/usecase.toml` | The study as a lifecycle (validate → run → negative → artifacts → report) |
| `scenarios/fixtures/usecase_fast_ramp.toml` | Negative case: a ramp too fast for 12 spins, which must fail |
| `docs/usecase-quantum-magnet.md` | Background, measured findings and the honest caveat |

### What happens on one run

```mermaid
flowchart TD
    subgraph you["you provide"]
        CF["circuit file<br/>circuits/usecase/ising_quench.py"]
        IN["arguments or input file<br/>h=1.0 t=1.5 steps=30, n=8"]
    end
    subgraph pp["pennypound"]
        PL["plan: placement<br/>device=auto → lightning.kokkos (≤16 spins)"]
        QJ["Catalyst qjit<br/>Python → MLIR → LLVM → native code<br/>(first call only, ~0.2 s)"]
        SIM["simulator runs the circuit<br/>2^n complex amplitudes"]
        CHK{"result within tol<br/>of the exact answer?"}
    end
    subgraph ref["independent exact physics (no circuit)"]
        EX["scripts/ising_exact.py<br/>scipy expm_multiply · eigsh"]
        GEN["scripts/usecase_inputs.py<br/>writes expect + tol into inputs/"]
    end
    CF --> PL
    IN --> PL
    PL --> QJ --> SIM --> CHK
    EX --> GEN --> IN
    CHK -- yes --> OK["✓ PASS"]
    CHK -- no --> BAD["✗ FAIL<br/>(shows expected value)"]
    OK --> RD[("results/runs/&lt;stamp&gt;-&lt;name&gt;/<br/>result.json · log.jsonl · input + circuit copies")]
    BAD --> RD
```

**Reading the output.** ✓ means the point matches exact physics within the method's tolerance; ✗
means it doesn't; `·` means no check. Every experiment ends with an **insight** box computed from its
own data, and saves `results/magnet/<experiment>-<stamp>/` with `table.csv`, `summary.md` and `runs/`
(full logs). Add `-v` to any `magnet.py` command to watch pennypound's logs while it runs.

---

## Set A: get oriented

### A1. Is everything installed and wired?
```bash
pennypound doctor
```
- **What it does:** 13 component checks without compiling anything: Python, the PennyLane/Catalyst/Lightning
  versions, the C compiler Catalyst links with, the simulators, input files, and more.
- **Intent:** rule out setup problems before spending compile time.
- **Goal:** every line `ok`.
- **You should see:** `lightning.qubit, lightning.kokkos, null.qubit; auto -> lightning.kokkos (<= 16 wires), lightning.qubit (more)`.

### A2. Validate the study without compiling
```bash
pennypound inputs/usecase/*.toml --dry-run -q
```
- **What it does:** for each input file, checks that the options fit the circuit, the simulator can be built,
  and every call's arguments fit. Nothing compiles.
- **Intent:** catch a typo in seconds, not after a minute of compiling.
- **Goal:** `VALID` for all 7 files.

### A3. First run: one quench, checked

```mermaid
flowchart LR
    I["all spins up<br/>|00…0⟩"] --> L
    subgraph L["repeat <code>steps</code> times (compiled loop), dt = t / steps"]
        direction LR
        ZZ["IsingZZ on every bond<br/>coupling: neighbours align"] --> RX["RX on every spin<br/>field: spins tip sideways"]
    end
    L --> M["measure<br/>⟨Z0⟩ magnetisation<br/>⟨Z0 Z1⟩ neighbour correlation"]
```
*`ising_quench.py`: one Trotter step = the coupling for dt, then the field for dt. More steps →
smaller dt → closer to the true continuous evolution (that's experiment B1).*
```bash
pennypound circuits/usecase/ising_quench.py 1.0 1.5 30 -o n=8 --expect '[0.180, 0.480]' --tol 0.01
```
- **What it does:** 8 spins, field h = 1, evolved to time t = 1.5 in 30 steps. It compares the result
  with the exact answer you pass in.
- **Intent:** see the whole loop once: arguments → device choice → compile → run → check → saved run.
- **Goal:** `PASS`, about `[0.1805, 0.4800]`. The magnetisation has already fallen from 1 to 0.18.
- **Try next:** `-o n=16`, a later time (`1.0 4.0 80`), or `-v` for every component's debug log.

### A4. What happened inside?
```bash
pennypound logs ising_quench --level INFO      # the run's log
pennypound show                                # its results, timings, versions, files
pennypound tui                                 # or browse runs interactively (F2)
```
- **Intent:** know where to look when something looks wrong.
- **Goal:** find the line `device=lightning.kokkos` (auto picked it for 8 spins) and the first call's
  compile time (about 0.2 s).

---

## Set B: can I trust the method?

### B1. How small must the time step be?
```bash
.venv/bin/python scripts/magnet.py trotter
.venv/bin/python scripts/magnet.py trotter --n 12 --t 3.0 --steps 10,20,40,80     # variation
```
- **What it does:** the same 8-spin quench to t = 2 with 5 → 160 Trotter steps, each compared with exact
  time evolution.
- **Intent:** the circuit approximates continuous time with discrete steps. That approximation error is
  real, and would also be there on hardware (on top of noise).
- **Goal:** find the step size where the error is negligible.
- **You should see (measured):**

  | steps | dt | error |
  |---|---|---|
  | 5 | 0.4 | 0.036 |
  | 10 | 0.2 | 0.0093 |
  | 20 | 0.1 | 0.0024 |
  | 40 | 0.05 | 0.0006 |

  Halving the step cuts the error **4×** (second order). dt ≤ 0.2 is already under 0.01, and the study uses dt = 0.05.

  ```mermaid
  %%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#1f77b4, #d62728, #2ca02c"}}}}%%
  xychart-beta
      title "B1 · |error| vs Trotter steps (8 spins, t = 2)"
      x-axis "steps" [5, 10, 20, 40, 80, 160]
      y-axis "|error| in ⟨Z0⟩" 0 --> 0.04
      line [0.0356, 0.0093, 0.0024, 0.0006, 0.0001, 0.0000]
  ```
- **Insight:** the method error is measurable and controllable. Pick dt from data, not by guessing.

### B2. Can the checks catch a wrong answer?
```bash
pennypound scenarios/fixtures/usecase_fast_ramp.toml
```
- **What it does:** prepares the 12-spin ground state with a ramp 4× too fast, and checks the result against the exact answer.
- **Intent:** a check that can't fail proves nothing. This one has to fail.
- **Goal:** `FAIL`, with `0.339` against the expected `0.984`.
- **Insight:** a green result means something, because a wrong result turns red.

---

## Set C: how big a simulation does the question need?

### C1. Does the answer depend on the number of spins?
```bash
.venv/bin/python scripts/magnet.py size
.venv/bin/python scripts/magnet.py size --exact-max 20       # also check 20 spins exactly (+1 min)
```
- **What it does:** the same quench on 4, 8, 12, 16 and 20 spins at times 0.5 → 4.
- **Intent:** a real magnet has billions of spins. A simulation has a few. When is "a few" enough?
- **Goal:** for each time, find the smallest ring that agrees with the largest.
- **You should see (measured, ⟨Z0⟩):**

  | spins | t=0.5 | t=1 | t=2 | t=3 | t=4 |
  |---|---|---|---|---|---|
  | 4 | 0.657 | 0.347 | **0.651** | 0.141 | 0.015 |
  | 8 | 0.657 | 0.342 | 0.097 | **0.179** | **0.505** |
  | 12 | 0.657 | 0.342 | 0.096 | 0.027 | 0.044 |
  | 16 | 0.657 | 0.342 | 0.096 | 0.027 | 0.008 |
  | 20 | 0.657 | 0.342 | 0.096 | 0.027 | 0.008 |

  Spins needed: t ≤ 1: 4, t = 2: 8, t = 3: 12, t = 4: **16**.

  ```mermaid
  %%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#1f77b4, #d62728, #2ca02c"}}}}%%
  xychart-beta
      title "C1 · ⟨Z0⟩ at t = 4 by ring size (all exactly right for their ring)"
      x-axis "spins" [4, 8, 12, 16, 20]
      y-axis "⟨Z0⟩ at t = 4" 0 --> 0.6
      bar [0.0148, 0.5049, 0.0443, 0.0075, 0.0075]
  ```
  *8 spins say 0.50, the converged answer is 0.008: a finite-size echo. Only bigger rings reveal it.*
- **Insight:** every row is exactly right *for its own ring* (all ✓), yet small rings give the wrong answer
  for the magnet you care about. The 8-spin 0.505 at t = 4 is an echo off the ring's own size.
  **Longer questions need bigger simulations.**

### C2. What does the magnetisation do over time?
```bash
.venv/bin/python scripts/magnet.py timeseries
.venv/bin/python scripts/magnet.py timeseries --fields 0.25,0.75,1.0,1.5,3.0 --tmax 6     # variation
```
- **What it does:** ⟨Z0⟩ every 0.25 time units for weak, critical and strong fields (12 spins). It shows a
  trend line in the terminal and writes `series_h*.csv`.
- **Intent:** see the physics, not just numbers.
- **You should see (measured):**

  | field | trend | late-time mean |
  |---|---|---|
  | 0.5 | `█████████████████` | +0.81 (stays magnetised) |
  | 1.0 | `██▇▆▆▆▅▅▅▅▅▅▅▅▅▅▅` | +0.04 (decays to ~0) |
  | 2.0 | `█▇▄▂▃▄▅▅▅▅▄▄▄▅▄▄▅` | −0.00 (swings past zero, lost) |

  ```mermaid
  %%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#1f77b4, #d62728, #2ca02c"}}}}%%
  xychart-beta
      title "C2 · ⟨Z0⟩ over time, 12 spins: blue h = 0.5 · red h = 1.0 · green h = 2.0"
      x-axis "time" [0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 2.75, 3, 3.25, 3.5, 3.75, 4]
      y-axis "⟨Z0⟩" -0.6 --> 1
      line [1.0, 0.971, 0.912, 0.871, 0.868, 0.882, 0.887, 0.877, 0.865, 0.854, 0.840, 0.822, 0.804, 0.790, 0.779, 0.768, 0.757]
      line [1.0, 0.887, 0.657, 0.467, 0.342, 0.250, 0.180, 0.132, 0.096, 0.069, 0.051, 0.037, 0.027, 0.021, 0.021, 0.029, 0.044]
      line [1.0, 0.571, -0.162, -0.524, -0.406, -0.116, 0.101, 0.156, 0.092, 0.003, -0.045, -0.043, -0.016, 0.003, -0.002, -0.008, 0.004]
  ```

- **Insight:** weak fields leave the magnet ordered and strong fields destroy the order, with the
  change happening around h ≈ 1. Set D finds that same transition from a different angle.
- **The variation teaches a lesson of its own:** with `--fields ... 3.0 --tmax 6` the strong-field rows turn ✗
  late (h = 3 from t ≈ 5.25). The insight explains why: Trotter error grows with field × step and with
  time. Fix it the way B1 taught you:
  ```bash
  .venv/bin/python scripts/magnet.py timeseries --fields 1.5,3.0 --tmax 6 --dt-trotter 0.025     # all ✓ (measured)
  ```

---

## Set D: map the phase transition

### D1. How slowly must the ground state be prepared?

```mermaid
flowchart LR
    I["every spin |+⟩<br/>ground state of a strong field"] --> R
    subgraph R["ramp: k = 0 … steps−1,  s = (k+½)/steps"]
        direction LR
        C["coupling = s<br/>0 → 1"] --> H["field = (1−s) + s·h<br/>1 → h"]
    end
    R --> M["measure ⟨Z0 Z_(n/2)⟩<br/>order across the ring"]
    R -. "too fast: state can't keep up<br/>when the gap is small" .-> X["excited state<br/>✗ wrong answer"]
```
*`ising_adiabatic.py`: slow enough and the state stays the lowest-energy state the whole way
(adiabatic theorem). The danger zone is crossing the transition, where the gap is smallest.*
```bash
.venv/bin/python scripts/magnet.py ramp
.venv/bin/python scripts/magnet.py ramp --ns 8,12,16 --steps 40,80,160,320,640      # variation (16 spins is slower)
```
- **What it does:** prepares the ordered ground state (h = 0.25) with ramps of 10 → 320 steps, on 8 and 12 spins,
  and compares with the exact ground state.
- **Intent:** the ramp only works if it's slow enough (the adiabatic theorem). How slow is "enough"?
- **You should see (measured):** error < 0.06 needs **80 steps for 8 spins, 160 for 12**.
- **Insight:** **bigger systems need slower preparation.** The ramp crosses the transition, where the
  energy gap shrinks as the ring grows. On hardware a slower ramp means a deeper circuit and more noise,
  so this is the trade-off to know in advance.
- **The variation gives a scaling law** (measured, `--ns 8,12,16`): **8 spins: 80 steps, 12: 160, 16: 320.**
  The required ramp doubles with every 4 spins added. Extrapolate before you book hardware time.

  ```mermaid
  %%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#1f77b4, #d62728, #2ca02c"}}}}%%
  xychart-beta
      title "D1 · ramp steps needed for error < 0.06 (h = 0.25)"
      x-axis "spins" [8, 12, 16]
      y-axis "ramp steps" 0 --> 350
      bar [80, 160, 320]
  ```

### D2. Map the transition
```bash
.venv/bin/python scripts/magnet.py phase
```
- **What it does:** the order across the ring for fields 0 → 2 (17 points), on 8 and 12 spins, each checked
  against the exact ground state.
- **Intent:** locate the phase transition.
- **You should see (measured):** order near 1 at weak field, collapsing around h ≈ 1. The steepest drop
  is at 1.0–1.125 for 8 spins and 0.875–1.0 for 12, so it sharpens with size. **Some weak-field points
  fail (✗) at h = 0 and 0.125**, and the insight explains why: in this schedule the field falls from 1 to h
  while the coupling rises, so a lower target sweeps through the transition faster.
- **Insight:** the failures are information. The method needs a slower ramp exactly where D1 said it would.

### D3. Refine with what you learned
```bash
.venv/bin/python scripts/magnet.py phase --ramp-steps 8:160,12:320
```
- **What it does:** repeats D2 with the doubled ramps that D2's insight suggested.
- **Goal:** every point ✓. **Measured: all 34 points pass** (12 spins at h = 0: 0.980 against exact 1.000).

  ```mermaid
  %%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#1f77b4, #d62728, #2ca02c"}}}}%%
  xychart-beta
      title "D3 · order across the ring vs field: blue 8 spins · red 12 spins"
      x-axis "field h" [0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0]
      y-axis "⟨Z0 Z_(n/2)⟩" 0 --> 1
      line [0.988, 0.979, 0.926, 0.789, 0.497, 0.225, 0.099, 0.049, 0.026]
      line [0.979, 0.979, 0.927, 0.799, 0.449, 0.124, 0.035, 0.013, 0.004]
  ```
  *Both collapse around h ≈ 1; the 12-spin curve drops more steeply. With infinitely many spins it becomes a sharp step at h = 1.*
- **Insight:** measure, find where the method breaks, fix it, verify. That's the loop that makes a
  simulation trustworthy.

---

## Set E: what does it cost?

### E1. Cost per spin
```bash
.venv/bin/python scripts/magnet.py cost
.venv/bin/python scripts/magnet.py cost --ns 18,20,22 --repeat 2       # push towards the wall (22 spins ~3 s per call)
```
- **What it does:** times one quench call at 4 → 20 spins (compile reported separately), with memory size.
- **You should see (measured):**

  | spins | amplitudes | memory | per call |
  |---|---|---|---|
  | 4 | 16 | 0.2 KiB | 0.3 ms |
  | 12 | 4,096 | 64 KiB | 3.3 ms |
  | 16 | 65,536 | 1 MiB | 47 ms |
  | 20 | 1,048,576 | 16 MiB | 0.71 s |

  Each spin costs **~2× time** at the top of the range and always **2× memory**. This Mac (32 GB)
  holds about **30 spins**, where one call would take ~11 minutes.

  ```mermaid
  %%{init: {"themeVariables": {"xyChart": {"plotColorPalette": "#1f77b4, #d62728, #2ca02c"}}}}%%
  xychart-beta
      title "E1 · time per call (ms) by number of spins, measured on this Mac"
      x-axis "spins" [12, 16, 18, 20, 22]
      y-axis "ms per call" 0 --> 3600
      bar [3.3, 46.6, 181.7, 744.1, 3463.2]
  ```
  *Every 2 spins ≈ 4× the time. Extend the bars to 30 spins and one call takes ~half an hour.*
- **Insight:** brute-force simulation hits a wall that no laptop or cluster escapes for long.
- **The variation** (`--ns 18,20,22`, measured): 0.18 s → 0.74 s → **3.5 s** per call, ×2.16 per spin, so
  a 30-spin call would take ~27 minutes even before memory runs out.

### E2. Same physics on every simulator?
```bash
.venv/bin/python scripts/magnet.py devices
.venv/bin/python scripts/magnet.py devices --n 18          # past the crossover: lightning.qubit wins
scripts/docker.sh run inputs/usecase/quench_n12.toml       # the same file in the Linux container
```
- **What it does:** the same 12-spin experiment on lightning.qubit and lightning.kokkos.
- **You should see (measured):** both all ✓; Kokkos 3.2 ms against lightning.qubit 5.4 ms per call at 12 spins.
- **Insight:** the circuit file never changes, only where it runs. `device=auto` picks the faster
  simulator by size (Kokkos up to 16 spins; see `docs/catalyst-devices.md`).
- **The variation** (`--n 18`, measured): lightning.qubit 169 ms against Kokkos 222 ms, so the crossover is real.
  With no exact reference at 18 spins (above `--exact-max`), the insight instead reports that the two
  simulators agree with each other to 1e-15.

---

### E3. Hit the wall: when the laptop says "quantum required"
```bash
pennypound circuits/usecase/ising_quench.py 1.0 2.0 40 -o n=26 --max-call-s 30     # exits with code 3
cat results/QUANTUM-REQUIRED.txt
pennypound circuits/usecase/ising_quench.py 1.0 2.0 40 -o n=34 --dry-run             # dry run: says it would stop
pennypound capacity circuits/usecase/ising_quench.py 1.0 2.0 40 -o n=26 --max-call-s 30   # will it fit? no run
pennypound machine                           # this computer: specs, measured bandwidth/compute, what fits
pennypound tui    # "will it fit?" panel updates as you type; F4 = this computer, live; ^R: the report pops up
```
- **What it does:** the execution layer has hard limits on the classical simulator (large circuits run on
  `lightning.qubit`). Before compiling, it checks the exact memory the state needs (2^n amplitudes) and
  a time forecast fitted from this machine's own earlier runs of the same circuit. During the run, it
  checks every call's measured time. Past a limit, the run stops instead of grinding: status
  `quantum-required`, exit code 3, an alert in the CLI or TUI, and `QUANTUM-REQUIRED.txt` in the run
  folder (latest copy in `results/`).
- **Intent:** turn "my laptop is slow" into a precise statement: where this machine got to, what the
  next size would cost, and what a quantum computer would need instead.
- **You should see (measured):** 26 spins stopped in preflight. The forecast was 1.25 min per call, from
  measured 20- and 22-spin runs growing ×2.09 per spin, against a 30 s limit. The report has three parts:

  | Part | What it says for 26 spins |
  |---|---|
  | 1 · Telemetry | Measured time per gate at 4 → 22 spins on this M5, and the largest completed size (22) |
  | 2 · Classical forecast | 2 GiB, ~1.25 min per call here; largest that fits: this Mac 29, 1 TB server 35, 1 PB cluster 45, ~10 PB supercomputer 48 spins |
  | 3 · Quantum forecast (theoretical) | 26 logical qubits, 2,080 gates, depth 120, 10,000 shots. Noisy hardware: ~130 ms of gate time, fidelity ~0.32 (needs error mitigation). Error-corrected: surface code distance 9, ~4,200 physical qubits, ~11 s |

- **The limits** (flags or environment variables, also inherited by isolated and container runs):

  | Limit | Flag | Env | Default |
  |---|---|---|---|
  | qubit cap | `--max-wires N` | `PP_MAX_WIRES` | none |
  | memory budget | `--mem-budget-gb GB` | `PP_MEM_BUDGET_GB` | 50% of RAM (16 GiB here, 29 qubits) |
  | time per call | `--max-call-s S` | `PP_MAX_CALL_S` | 300 s |

- **Estimates come from the run itself.** When the guard stops a request, the run measures the *same call*
  (same arguments, same simulator) at the largest sizes that fit, within a 30 s budget
  (`PP_CALIBRATE_S`; `PP_CALIBRATE=0` skips it). Every forecast in the report is extrapolated from those
  measurements. Measured for 26 spins: 18 → 20 → 22 spins took 0.16 → 0.71 → 3.3 s per call (×2.06 per
  spin), so 26 spins → ~1.16 min, over the 30 s limit. Bonus finding: the *result* was identical at all
  three sizes, so for t = 2 a 22-spin run already answers the 26-spin question.
- **"The experiment and the limits it hit"** comes right after the summary. It names every parameter
  (h = 1.0 field, t = 2.0 time, steps = 40, dt = 0.05 step, n = 26 spins) and checks every constraint with
  its value, where that value came from, what the request needs, the condition, and ✓/✗:

  | constraint | limit (source) | needs | condition | result |
  |---|---|---|---|---|
  | qubit cap | none (default) | 26 qubits | no cap set | ✓ |
  | memory budget | 16 GiB (default: half of RAM) | 2 GiB | 2 GiB ≤ 16 GiB | ✓ |
  | time per call | 30 s (`--max-call-s`) | ~1.16 min (from this run) | 1.16 min ≤ 30 s | ✗ hit |

- **Reports are kept.** `results/QUANTUM-REQUIRED.txt` is the latest *real* run; every real report is also
  archived in `results/quantum-required/<stamp>-<name>.txt` (+ `.json`). Lifecycle scenarios and tests
  write only into their own run folders (`PP_REPORT_LATEST=0`), so they never overwrite your run.
- **The report is written to be read top to bottom:** *in one minute* (asked / completed / couldn't do /
  would need / quantum), then **this computer** (chip, 4P+6E cores, 10-core GPU, 32 GB unified memory,
  *measured* 105 GB/s memory bandwidth and 515 GFLOP/s), **what was completed** (every earlier run of this
  circuit with its checks, and a growth chart with the forecast marked), **what this computer can't do**
  (per size: memory, forecast time, the best any simulator could do here, and a verdict), **what a quantum
  computer would need** (every term explained), caveats, next steps and a glossary. A JSON copy sits
  next to it. Measured finding: at 22 qubits each gate streams the whole state through memory at about
  two thirds of the measured bandwidth, so **the simulator is limited by moving data, not arithmetic**.
  At 26 qubits even a perfect simulator on this Mac would need 42 s per call.
- **Insight:** the wall is measurable and the system tells you exactly where it is. The quantum
  numbers are order-of-magnitude estimates under assumptions printed in the report (100 ns two-qubit
  gates, 0.1% error, 1 µs code cycles), not a benchmark of a real machine. For *this* 1D model a
  classical shortcut exists, and the report says so too.

---

### E4. Push it: feel this computer work
```bash
scripts/push.sh one 24          # one 24-qubit quench (~15 s) with the live hardware panel
scripts/push.sh quick           # 20 → 24 qubits, 1 and 4 parallel workers (~1 min)
scripts/push.sh big             # 24 → 26 qubits: 1 GiB states, ~1 min per call, 4 workers ~2.5 min (~5 min)
scripts/push.sh max             # 26 → 28 qubits: 4 GiB states, up to 24 GiB in all (20+ min)
.venv/bin/python scripts/magnet.py push --sizes 22,24,26 --workers 1,2,4,6 --stop-after-s 300   # every knob
pennypound machine --refresh    # re-measure this computer's bandwidth (1 core and all cores) and compute
```
- **What it does:** climbs to bigger quantum states and runs several independent simulations at once (one
  per worker process), while a **live hardware panel** above the logs shows:
  - **cores:** how many of the 10 cores this run keeps busy;
  - **memory:** this run's, and the whole system's;
  - **bandwidth:** how many GB/s each call pushed through memory, against this chip's measured limits;
  - **call:** the current call's elapsed time against its forecast, with an ETA;
  - **workers:** one row per worker process.

  Every `pennypound` run now shows this panel on a terminal (`--no-monitor` turns it off; off a terminal it
  logs a `telemetry` line every 5 s). It saves samples to `telemetry-*.jsonl`, a summary in `result.json`,
  and a "what this computer did" block at the end.
- **Intent:** make the local processing tangible. Watch a single simulation light up one core and fill memory
  bandwidth, then watch four of them saturate the chip.
- **What to know first:** both simulators run **single-threaded** on macOS (no OpenMP), so one simulation
  uses one core however big it is. Parallel workers are how you light up more cores. The real limit is
  **memory bandwidth**: each gate streams the whole state through memory, and all cores share it.
- **You should see (measured on this M5):**

  | qubits | workers | per call | cores busy | peak memory | bandwidth moved | throughput |
  |---|---|---|---|---|---|---|
  | 24 | 1 | 15 s | 1.0 | 0.85 GiB | 69 GB/s | 1× |
  | 24 | 4 | 34 s each | 4.0 | 2.7 GiB | 122 GB/s | 1.8× |
  | 26 | 1 | 64 s | 1.0 | 2.6 GiB | 70 GB/s | 1× |
  | 26 | 4 | 148 s each | 4.0 | **8.75 GiB** | **121 GB/s = 91% of the chip's all-core maximum** | 1.7× |

  This computer moves **107 GB/s with one core and 133 GB/s with all cores at once** (`pennypound machine`).
  One simulation uses about two-thirds of the one-core figure. Four use 91% of everything the chip has, which
  is why they deliver 1.7× the work rather than 4×.
- **Insight:** you can *watch* the classical wall arrive. More cores help only until memory bandwidth is
  full. After that the only lever left is fewer numbers to move, which a quantum computer provides by
  holding the state in its qubits.

---

## Set F: the whole study, and making it yours

### F1. One checked lifecycle and its report
```bash
scripts/lifecycle.sh usecase --dry-run       # validate everything first (seconds)
scripts/lifecycle.sh usecase                 # doctor → validate → quench 4-20 → phase → negative → artifacts → report
cat results/usecase/report.md
```
- **Goal:** `PASS 8/8`, and a report with three tables: size dependence, cost and phase diagram.

### F2. Change the question
```bash
# different times, time step or ramp lengths for the whole study: edit TIMES, DT or PHASE at the top of
# scripts/usecase_inputs.py, then regenerate the exact references (~1 min: the 20-spin solve)
.venv/bin/python scripts/usecase_inputs.py
pennypound inputs/usecase/*.toml

# one-off runs with your own parameters (no input file needed)
pennypound circuits/usecase/ising_quench.py 0.5 6.0 120 -o n=14
pennypound circuits/usecase/ising_adiabatic.py 1.0 320 0.25 -o n=12
python circuits/usecase/ising_quench.py 2.0 3.0 60 -o n=10 -v      # circuit files run themselves too
```

### F3. Build your own circuit in the same style
```bash
pennypound new my_magnet                     # scaffold circuits/my_magnet.py (runnable straight away)
pennypound circuits/my_magnet.py 0.5
pennypound tui circuits/my_magnet.py         # edit args, pick a device, ^R to run, watch the log
```
Ideas: add a second coupling (Z_i Z_(i+2)) and see whether the transition moves, or measure ⟨X0⟩
instead of ⟨Z0⟩. Without an exact reference, use B1's method: halve the step until the answer stops
changing.

---

## Command reference

| Command | Purpose |
|---|---|
| `scripts/demo_magnet.sh [--no-pause] [--from D1] [--list]` | Guided tour of every step above (`--from` takes a step id or number) |
| `pennypound doctor` | Component checks, no compile |
| `pennypound FILE.py ARGS -o n=N [--expect V --tol X] [-d DEVICE] [-v]` | Run a circuit file directly |
| `pennypound FILE.toml [...] [--dry-run]` | Run (or validate) input files |
| `pennypound runs` / `show [NAME]` / `logs [NAME] [--level INFO]` | Inspect past runs |
| `pennypound tui` | Interactive: pick, run, watch, browse |
| `.venv/bin/python scripts/magnet.py {trotter,size,timeseries,phase,ramp,cost,devices,all} [-v]` | The experiments (`--help` for options) |
| `.venv/bin/python scripts/usecase_inputs.py` | Regenerate exact-reference inputs |
| `.venv/bin/python scripts/usecase_report.py` | Rebuild `results/usecase/report.md` |
| `scripts/lifecycle.sh usecase [--dry-run]` | The whole study as a checked lifecycle |
| `scripts/docker.sh run inputs/usecase/quench_n12.toml` | Same study file in the Linux container |
| `pennypound FILE.py ARGS --max-call-s S [--max-wires N] [--mem-budget-gb GB]` | Classical limits; past them: exit 3 and `QUANTUM-REQUIRED.txt` |
| `pennypound capacity FILE.py ARGS [-o n=N] [--json]` | Will it fit on this computer? Memory, forecast time, verdict, no run |
| `pennypound machine [--refresh] [--json]` | This computer: specs, measured bandwidth and compute, what fits |
| `scripts/push.sh {one N,quick,big,max}` / `magnet.py push --sizes --workers --stop-after-s --max-mem-gb` | Push this computer: bigger states, parallel workers, live hardware panel |
| `pennypound FILE.py ... [--no-monitor] [--sample-s S]` | The live hardware panel during any run (on by default on a terminal) |
| `pennypound tui` → F4 | Live view of this computer: CPU and memory meters, the running simulation, capacity table |

## Troubleshooting

| Symptom | Fix |
|---|---|
| `doctor` shows FAIL | Read its detail line; `scripts/setup.sh` re-creates the environment |
| A run seems stuck | Catalyst compiles on the first call (~0.2–1 s here, ~3.5 s at 22 spins); add `-v` to watch. For hangs: `--timeout 120` |
| A loop over `magnet.py` options does nothing in zsh | zsh doesn't split `$cmd` into words; use `bash -c "... $cmd"` or `${=cmd}` |
| ✗ in an experiment | Read its insight box first. It usually names the cause (step too big, ramp too fast, ring too small) |
| 20-spin rows say "no exact ref" | Add `--exact-max 20` (the exact solve takes ~1 min) |
| No colours or tables | Output isn't a terminal, or `--plain` / `NO_COLOR` is set; the plain output carries the same content |
