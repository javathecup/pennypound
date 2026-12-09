# [ARCHIVED 2026-12-08] MVP: Metal bridge in a coprocessor function

> Superseded by the C + D direction in [../MVP.md](../MVP.md). Kept for the record. Why it was dropped: it adds no capability over the precompiled CPU decoder (same lookup, ~230× slower), and it bypasses Backline's GPU path instead of exercising it. See [../FINDINGS.md](../FINDINGS.md) §7.

**One-line goal:** run Backline's demo 3 shape, *controller CPU → GPU coprocessor with a precompiled decoder*, on this Mac, with the **Apple M5 GPU (Metal) doing the decoding mid-shot**, and prove it with measurements.

Today every decode runs on the CPU, in the same process as the simulator (memcpy plus a C function). The MVP replaces "a CPU function decodes" with "the GPU decodes", without changing Catalyst, and gives honest numbers.

Background: [FINDINGS.md](FINDINGS.md) · [spikes/metal/RESULTS.md](spikes/metal/RESULTS.md) · [ARCHITECTURE.md](ARCHITECTURE.md)

---

## 1. Where the MVP sits among Backline's demos

Tiers and demos from Backline's [`demos/README.md`](https://github.com/PennyLaneAI/backline/blob/main/demos/README.md), mapped to this Mac:

| Demo | Upstream | On this Mac |
|---|---|---|
| 1 | local CPU → local CPU, memcpy, Steane (precompiled) | ✔ native: runs from the release |
| 1a | local CPU → local CPU over RDMA (Soft-RoCE) | ✘ no verbs on macOS |
| 2 / 2a | remote CPU → remote GPU, qLDPC, Triton decoder (`hip:`/`cuda:`) | ≈ done as `demos/demo2_local.py`: same circuit, memcpy, C decoder on the CPU |
| **3** | **remote CPU → remote GPU, Steane, precompiled decoder** (upstream says start here: it exercises the GPU path without Triton) | **← MVP:** local CPU → **Apple GPU**, precompiled Metal decoder |
| 4 / 5 | FPGA → GPU | ✘ hardware |

Demo 3 is the right target for the same reason upstream gives: it's the GPU path in its simplest form, with a precompiled decoder and no Triton.

---

## 2. Design: a Metal bridge inside a CPU coprocessor function

```
 controller thread (lightning.qubit)          coprocessor thread (memcpy session)         Apple GPU
 ─────────────────────────────────            ───────────────────────────────────         ─────────
 qp.backline.decode(syn, decoder_id)
   frame {value, id, seq} ───────────────►    dk_metal_decode(frame,...)   (b1 signature)
                                                write syndrome → shared MTLBuffer
                                                encode + commit dispatch ───────────────►  lut / BP kernel
                                                wait (spin on completion)  ◄───────────────  correction → shared buffer
                                                served_counter++
   correction ◄──────────────────────────────   return 8 bytes
```

Why this shape:
- **No Catalyst changes and no new transport.** It's an ordinary `qp.CoprocessorFunction` dylib using the b1 signature. It goes in with `scripts/e2e.sh --decoder ... --decoder-symbol ...`, exactly like `hgp_decoder`.
- **Unified memory:** syndrome and correction buffers are `MTLStorageModeShared`, so nothing is copied.
- **Uses what we measured to work.** Dispatch per request is correct at p50 193 µs. The persistent kernel isn't usable yet (CPU→GPU visibility), so it's a research track, not an MVP dependency.
- **Setup happens when the library loads** (`__attribute__((constructor))`): device, queue, runtime shader compile (45 ms), pipeline and buffers. The first shot doesn't pay for it.

The kernel tables come from the same code spec as the CPU decoder (decoderkit L0→L1 codegen), so the GPU and CPU decoders can't disagree. The MVP can begin with the [[13,1,3]] lookup table we already trust.

---

## 3. Scope

**In**
1. `decoderkit/backends/metal_bridge/dk_metal.mm`: the b1-signature function plus Metal setup and dispatch, with the decoder's shader source embedded as a string.
2. Kernels: the `hgp13` lookup table (both bases, chosen by `decoder_id`) and the Steane lookup table (to compare with upstream's CPU Steane decoder in demo 1's configuration).
3. **Proof the GPU did the work:** the kernel increments a GPU-side counter in a shared buffer. The library exposes `dk_metal_stats()` (served, failures, last-dispatch ns), which the e2e runner reads through ctypes after a run.
4. **Loud failure:** a dispatch error or deadline (default 50 ms) returns 0 bytes, which Backline counts as a failed round. It also increments the failure counter, and the e2e runner fails the run if `failures > 0` or `served != expected`. This addresses the silent-failure finding.
5. **e2e integration:** a new `--expect-gpu-served` check plus a `metal` preset in `scripts/e2e.sh`.
6. **Measurements logged through `app/obs.py`:** Backline shot latency (Metal decoder vs CPU decoder), per-decode GPU time, and the share of the shot.

**Out (post-MVP)**
- Real-time persistent kernels (research track, §6).
- A shared-memory transport or long-running service.
- BP/OSD on the GPU, and MLX batch decoding.

---

## 4. Acceptance criteria

| # | Criterion | How it's checked |
|---|---|---|
| A1 | Stage C passes with the Metal decoder: I/X/Y/Z all corrected; stage B (control) still breaks | `scripts/e2e.sh full --decoder <metal.dylib> --decoder-symbol dk_metal_hgp13` exits 0 |
| A2 | **The GPU served every decode:** `served == shots × 26` and `failures == 0` | `dk_metal_stats()` read by the e2e runner and checked |
| A3 | Matches the CPU on 10⁶ syndromes: GPU correction == CPU lookup correction for every sample | Standalone ctypes soak, no Catalyst (the guide's "echo tool first" step) |
| A4 | Numbers reported against the CPU baseline: decode p50/p99 and shot-time delta | Written to `runs.jsonl`; expected about 200 µs per decode, so demo 2 goes from about 13 to 18 ms per shot |
| A5 | Survives `scripts/soak.sh 5 metal` (fresh processes, each paying setup) | soak summary all green |

The MVP passes on **correctness and provenance** (A1–A3, A5). Latency (A4) is reported, not gated: it's expected to be slower than the CPU, and the MVP's job is to measure that honestly.

---

## 5. Build steps

| Step | Deliverable | Est. |
|---|---|---|
| 1 | `dk_metal.mm` with an embedded `hgp13` lookup kernel; setup in the constructor; b1 signature; stats and deadline | ½ day |
| 2 | Standalone ctypes harness: exhaustive single-error check plus a 10⁶-sample comparison with the CPU decoder (A3) | ½ day |
| 3 | e2e: `--expect-gpu-served`, stats readback, `metal` preset (A1, A2, A4) | ½ day |
| 4 | Steane kernel, plus a run of demo 1's configuration with the GPU decoder | ½ day |
| 5 | Soak (A5); write results into `FINDINGS.md` | ¼ day |

About **2–2.5 days** in total. Every primitive it relies on (Objective-C++ build, runtime compile, shared buffers, correct dispatch) has already been shown to work on this machine.

---

## 6. After the MVP: making the GPU *fast*

Ordered by expected payoff, each an experiment with a measured exit:

1. **Lower dispatch overhead:** reuse command buffers and encoders, `MTLDispatchTypeConcurrent`, untracked hazard tracking, polling instead of `waitUntilCompleted`. Goal: find the floor below 72 µs.
2. **`MTLSharedEvent` chaining:** keep a queue of pre-encoded dispatches, each waiting on an event value the CPU signals. This avoids encoding on the hot path.
3. **A persistent kernel, revisited:** Metal 4 primitives and buffer cache modes (open items in `spikes/metal/RESULTS.md`). If CPU→GPU visibility can be made to work, it becomes a `LaunchOnce`-style **`memcpy_gpu` Metal backend**, which matches upstream's GPU design.
4. **Batch where it wins:** MLX/Metal batch decoding for logical error rate sweeps (throughput, off the real-time path).

Alongside, on the CPU: set `THREAD_TIME_CONSTRAINT_POLICY` from inside the decoder on its first call, so the coprocessor polling thread asks for real-time scheduling on a P-core, then measure p99 jitter before and after.

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| ~200 µs per decode makes demo-2 shots about 40% slower | Expected and reported (A4); the MVP proves the path, and §6 makes it faster |
| The GPU stalls (thermal limits, other GPU work) and hits the deadline | The deadline returns a failed round plus a failure counter; the run fails loudly (A2) |
| Constructor-time Metal setup inside a process Catalyst controls | If it misbehaves, set up lazily on the first call and warm up with one throwaway decode |
| The decoder signature changes when Catalyst is upgraded | The function is built per version (b1 now); a version layer is in ARCHITECTURE L2 |
