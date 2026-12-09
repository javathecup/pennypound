# ROI: is decoderkit worth building?

The first question is the one that matters most: **does decoderkit beat the decoders Backline already ships?** Then cost against return for each track.

Costs are in **engineering days** (yours plus mine), from the [ARCHITECTURE.md](ARCHITECTURE.md) roadmap. Tags: **[measured]** on this M5, **[estimate]** a judgement you should challenge. Evidence for §1: [spikes/vs_default/RESULTS.md](spikes/vs_default/RESULTS.md).

Written 2026-12-08, against Catalyst 0.16.0b1 / PennyLane 0.46.0b1 and Backline `main@7cf53df`.

---

## 1. Against the defaults

Backline's demos use two decoders ([demos/README.md](https://github.com/PennyLaneAI/backline/blob/main/demos/README.md)):

| Upstream default | Used in | Code | Runs on this Mac? |
|---|---|---|---|
| **Steane, precompiled** (`libsteane_coprocessor_cpu`, an 8-entry table) | Demos 1, 1a, 3, 4 | [[7,1,3]] | ✔ Demo 1 runs: 1000/1000 shots, 19.7 µs per shot [measured] |
| **BP-OSD from Python** (`css_bp_decoder`, Triton) | Demos 2, 2a, 5 | [[13,1,3]] HGP | ✘ Triton targets only `hip:`/`cuda:`, and Triton isn't installed |

### 1.1 Steane: decoderkit cannot beat it

| | Upstream default | Best possible (ML) | decoderkit could reach |
|---|---|---|---|
| Logical error rate, p = 10⁻³…10⁻¹ | **identical to ML at every p** [measured, exact] | — | the same, no better |
| Per-call latency | **0.87 ns** [measured] | — | ~1 ns; the round trip (841 ns) dominates either way |

The default is already optimal: the Steane code is a perfect code, and its 8-entry table is the maximum-likelihood decoder. **No decoder, from decoderkit or anywhere else, can improve Steane decoding on accuracy or latency.** If Steane is all you run, decoderkit's D track has **zero return** on decoding quality.

### 1.2 [[13,1,3]] (demo 2's code): decoderkit can beat both alternatives

| Decoder | Logical error rate vs optimal | Latency per call | Runs here? |
|---|---|---|---|
| Upstream BP-OSD (10 iterations), via reference `ldpc` | **+11 to +19% worse** [measured, exact] | 1.69 µs on CPU (incl. Python) | Only as a CPU reference |
| Ours (`demos/hgp_decoder.c`) | **+10 to +22% worse**; 15/64 syndromes unfilled [measured, exact] | 1.18 ns | ✔ |
| **decoderkit `--algo ml`** (exhaustive ML table) | **0%, optimal at every p**, from one fixed table [measured, exact] | ~1 ns (same 64-entry lookup) | ✔ once built |

So for this code, decoderkit's first output would be:
- **10–22% fewer logical errors** than today's decoder, and 11–19% fewer than upstream's BP-OSD;
- **~1,500× faster per call** than BP-OSD on the CPU, and able to run on this Mac at all, which the Triton path can't.

### 1.3 Where that edge stops

The ML table needs every error pattern enumerated: 2ⁿ patterns per basis. That's instant at n = 13, fine up to roughly n ≈ 20–25, and impossible beyond. Bigger codes (surface d ≥ 5, larger qLDPC codes) need BP-OSD or matching. There, decoderkit competes with upstream's Triton BP-OSD only on *running on a Mac*, not on accuracy, until Phase 4 brings better algorithms.

**Summary:**

| Your workload | Does decoderkit outperform the default? |
|---|---|
| Steane only (`qec_code="steane"`) | **No.** The default is optimal. |
| Small custom codes (≤ ~20 qubits), like demo 2's [[13,1,3]] | **Yes: 10–22% fewer logical errors, same ~1 ns.** |
| Large qLDPC codes | Not on accuracy (same algorithm family). It does give a decoder that runs on macOS, which upstream's Triton path doesn't. |

---

## 2. Is demo 2's setup the right model for this Mac?

Partly. [Demo 2](https://github.com/PennyLaneAI/backline/blob/main/demos/demo_2_remote_cpu_to_remote_gpu_triton.py) combines four things:

| Part of demo 2 | Fit for this Mac |
|---|---|
| The circuit: [[13,1,3]], I/X/Y/Z on every qubit, mean stabilizers | ✔ **Already running** as `demos/demo2_local.py` and `scripts/e2e.sh` (8/8 pass) |
| Decoder defined in Python from `Hx`/`Hz` (`css_bp_decoder(Hx, Hz, ...)`) | ✔ **Right model.** This is exactly what `dk build` mirrors: code matrices in, decoder out |
| Triton BP-OSD on an AMD GPU (`platform="hip:gfx90a:64"`) | ✘ No Triton Metal backend; and for this code, BP-OSD is 11–19% less accurate than the ML table (§1.2) |
| Remote CPU → remote GPU over RDMA | ✘ No RDMA on macOS; memcpy (in-process) or dkshm (track C) instead |

The best version of demo 2 for this rig is: **demo 2's circuit + demo 2's "decoder from the code matrices" workflow + an ML table on a P-core + memcpy.** That's decoderkit Phase 1, and it's the configuration that beats upstream.

---

## 3. Bottom line per track

| Track | Cost | Return | Verdict |
|---|---|---|---|
| **D: decoder kit** | 2–3 days | Optimal decoders for small codes (−10 to −22% logical errors vs today, §1.2); verification that catches silent signature bugs; new codes without hand-written C. **No gain for Steane.** | **High** if you use codes beyond Steane. **Low** if Steane is all you need |
| Spikes 0c + 0d | 1 day | Settles C's two biggest risks | **High**, if C is on the table |
| **C: `dkd` + `dkshm`** | 3–4 days (+2 to harden) | Decoder that stays up across runs; loud failures; owns its thread. Adds latency (target ≤ 2 µs vs 0.84 µs), doesn't improve accuracy | **Medium.** Only if you want the service |
| **B: GPU batch** | 2.5–3.5 days | CPU already does 205 M shots/s [measured]; exact enumeration beats sampling for small codes anyway | **Low now.** Defer until BP or large codes |
| Real-time GPU (archived) | — | ~230× slower than the CPU, no accuracy gain | **Negative** |

---

## 4. What you have today, for free

From `scripts/e2e.sh full`, re-run 2026-12-08: **PASS 8/8** [measured]. Stage C corrects I/X/Y/Z on [[13,1,3]]. Decoding takes 21.9 µs of a 12.9 ms shot (0.17%); round trip 841 ns. Upstream demo 1 (Steane, precompiled) also runs.

The decoder isn't the bottleneck for speed. Simulation is 99.8% of the shot. decoderkit's value is in **accuracy** (for non-Steane codes), **correctness checks**, **reuse** and **operability**, not speed.

---

## 5. Costs in detail

| Item | Days | Notes |
|---|---|---|
| Phase 1 (D): kit with `ml` + `lut` for hgp13 and Steane | 2–3 | Codegen, exact-LER verify, b1 + service adapters |
| Spike 0c: backend plug-in | 0.5 | Can Catalyst load our transport backend? |
| Spike 0d: shared-memory round trip | 0.5 | Is cross-process fast enough? |
| Phase 2 (C): `dkshm` + `dkd` (MVP) | 3–4 | Includes kill/restart drill and soak |
| Phase 3: robustness | 2 | launchd, `/health`, real-time thread policy |
| B1: batch decoding | 2.5–3.5 | Only worth it with BP or large codes |
| Phase 4: BP / NEON / more codes | 5–10 | For codes too big to enumerate |

**Ongoing:** 0.5–1 day per Catalyst upgrade (signature changes, C++ transport interface) [estimate].

---

## 6. Risks to the return

| Risk | Effect | Hedge |
|---|---|---|
| You only ever run Steane | D's accuracy return is zero (§1.1) | Decide the code roadmap (D4) before building |
| Upstream adds a Metal/CPU path for `css_bp_decoder` | Shrinks the "runs on a Mac" argument for large codes | The ML-table advantage for small codes still stands |
| Circuit-level noise reorders decoders | §1.2's gap could shrink | Re-measure with `e2e.sh` error sweeps once the ML decoder exists |
| Spikes 0c/0d fail | C costs more or is blocked | Spikes come before the 3–4 days |
| Upgrade churn in a beta stack | Ongoing tax, mostly on C | Version layer; in-process mode always works |

---

## 7. Recommendation

1. **Decide the code roadmap first (D4).** If it's Steane only, stop: the default is optimal. If it includes [[13,1,3]] or other small codes, continue.
2. **Build D with `--algo ml`** (2–3 days). Exit: the kit-built hgp13 decoder matches ML exactly in `exact_ler.py` and passes the same `scripts/e2e.sh full` suite that passes today.
3. **Then decide C** with spikes 0c/0d in hand.
4. **B after BP.**

These are recommendations; D4, D10 and whether to build C at all are your decisions.
