# decoderkit vs the defaults: accuracy and latency

Measured 2026-12-08 on the Apple M5. All logical error rates (LER) are **exact**: every error pattern is enumerated (2⁷ for Steane, 2¹³ for hgp13) under code-capacity noise (independent bit flips with probability p, perfect syndrome measurement). "ML" is the maximum-likelihood decoder, the best any decoder can do.

| Script | What it does |
|---|---|
| `exact_ler.py` | Steane default vs ML; our hgp13 table vs ML (`.venv`) |
| `bposd_ref.py` | Upstream demo 2's algorithm (BP-OSD, 10 iterations) via the reference `ldpc` 2.4.1 package (needs its own env; see the docstring) |
| `vs_steane.c` | Per-call latency of the precompiled Steane decoder vs our hgp13 decoder; Monte Carlo cross-check (2×10⁷ shots per p) |

## 1. Steane [[7,1,3]]: upstream's precompiled decoder (demos 1, 1a, 3, 4)

| p | Upstream default | Optimal (ML) | Gap |
|---|---|---|---|
| 0.001 | 2.090e-05 | 2.090e-05 | **0.0%** |
| 0.01 | 2.004e-03 | 2.004e-03 | **0.0%** |
| 0.05 | 4.149e-02 | 4.149e-02 | **0.0%** |
| 0.1 | 1.306e-01 | 1.306e-01 | **0.0%** |

- Corrects 7/7 single-qubit errors and matches minimum weight on 8/8 syndromes.
- **0.87 ns per call**, in-process and warm. A Backline round trip is ~841 ns, so the decoder is about 0.1% of it.
- End to end, upstream demo 1 runs on this Mac: `demos/demo1_local.py null` → 1000/1000 shots `000`, 19.7 µs per shot on `null.qubit` (timing only; `null.qubit` isn't physics).

**Verdict: the Steane default cannot be beaten, on accuracy or on latency.** It's a perfect code with an optimal 8-entry table.

## 2. [[13,1,3]] hypergraph product code (demo 2's code)

| p | Ours (`hgp_decoder.c`) | Ours, 15 holes filled | Upstream's algorithm: BP-OSD (10 iters, OSD-0) | **Optimal (ML) table** |
|---|---|---|---|---|
| 0.001 | 2.295e-05 (+9.7%) | 2.291e-05 | 2.488e-05 (+19.0%) | **2.091e-05** |
| 0.01 | 2.243e-03 (+11.4%) | 2.212e-03 | 2.378e-03 (+18.1%) | **2.013e-03** |
| 0.05 | 4.961e-02 (+17.4%) | 4.669e-02 | 4.848e-02 (+14.7%) | **4.226e-02** |
| 0.1 | 1.639e-01 (+22.1%) | 1.476e-01 | 1.490e-01 (+10.9%) | **1.343e-01** |

- **Our table has 15 of 64 syndromes unfilled.** Those need a weight-3 correction, which our table never builds, so the decoder returns "no correction" for them.
- **One ML table built at p = 0.01 is optimal at every p tested** (gap 0.00% from 10⁻³ to 10⁻¹). It's still a 64-entry lookup, so it costs the same ~1 ns.
- BP-OSD, upstream demo 2's algorithm, is 11–19% worse than ML on this small code. Its CPU reference costs 1.69 µs per call including Python overhead. Upstream runs it on an AMD GPU through Triton, which isn't available on macOS.
- Per call, our hgp13 table takes 1.18 ns.

**Verdict:** for codes small enough to enumerate (roughly ≤ 20–25 qubits per basis), an exhaustively built ML table beats both the hand-written table and BP-OSD, by **10–22%** fewer logical errors, at **no latency cost**. That's what `dk build --algo ml` should produce.

## Caveats

- Code-capacity noise only. Circuit-level noise (faulty syndrome measurements) changes the absolute numbers. The ranking of decoders on the same syndromes doesn't depend on that.
- Only the Z-check basis is shown for hgp13. The X basis is symmetric for this code (`Hx`/`Hz` are transposed sectors), but it hasn't been run.
- Upstream's GPU BP-OSD may differ in details from `ldpc` (OSD variant, message schedule). Its ballpark should match.
