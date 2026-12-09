# MVP: a decoder service on the Mac that PennyLane programs decode against

**One-line goal:** a PennyLane/Catalyst program in one process decodes mid-shot through a decoder hosted by `dkd`, a long-running process on this Mac, over `dkshm` (a shared-memory Backline transport). The decoder is built by `dk` from a code spec, and the **same** library still works in-process.

This is direction **C + D** from [ARCHITECTURE.md](ARCHITECTURE.md) v0.3. It replaces the Metal-bridge MVP ([archive/MVP-metal-bridge.md](archive/MVP-metal-bridge.md)), which added no capability over the precompiled CPU decoder. The GPU's role moves to track **B** (batch decoding, §5).

---

## 1. What it proves that doesn't exist today

| Today | After the MVP |
|---|---|
| Decoders are hand-written C (`demos/hgp_decoder.c`); its table leaves 15/64 syndromes empty | `dk build --code hgp13 --algo ml` produces a verified, optimal decoder |
| The decoder lives inside each PennyLane process (memcpy) | A decoder service stays up across many PennyLane processes |
| A decode failure across processes was **silent** (FINDINGS §3) | A dead or restarted service fails the program **loudly**, within 50 ms |
| No way to prove decodes happened | dkd counts every decode; e2e checks `served == shots × 26` |
| We can't tune the decode thread (it belongs to Catalyst) | dkd owns its worker thread (QoS, RT policy, jitter measurements) |

Backline on Linux gets the "service in another process" shape from RDMA. On macOS, this is the native replacement.

### What gets better, and what doesn't

| | Effect | Size | Comes from |
|---|---|---|---|
| **Accuracy** | Fewer wrong corrections for [[13,1,3]] | 10–22% fewer logical errors (e.g. at p = 1%: ~2,243 → ~2,013 failures per 10⁶ decodes) [measured, exact] | M1 (decoder kit). A one-time gain, on day one. **None for Steane**: its default is already optimal |
| **Speed** | None. Decoding is 0.17% of a shot; the simulator is 99.8% | — | — |
| **Speed in service mode** | Slightly *slower*: round trip 0.84 µs → target ≤ 2 µs (up to ~30 µs on a 12.9 ms shot) | small cost | M2–M5 (`dkd`) |
| **Reliability** | Decoder outlives scripts; dead service fails loudly; every decode counted | — | M3–M5 (`dkd`) |
| **Effort per new code** | Minutes from a spec instead of a day of hand-written C, with tests that catch silent bugs | grows with each code added | M1 (decoder kit) |

So "better over time" is about cost and reliability, not runtime performance. The only performance change is accuracy, and it's fixed and one-time.

---

## 2. Scope

**In**
1. **Spike 0c:** an out-of-tree controller backend loaded through `init_args={"backend_lib", "config"}`. Settles what the coprocessor node needs in service mode.
2. **Spike 0d:** a raw shared-memory round trip between two C processes, spinning and parked.
3. **Phase 1 (D):** `codes/hgp13.py`, `ml` table codegen, `dk_core`, b1 + service adapters, `dk build` / `dk verify`.
4. **Phase 2 (C):** `dkshm` controller backend + coprocessor stub, `dkd` with static channels, e2e `--transport dkshm` and `--expect-served`, an `e2e.sh service` preset.

**Out (Phase 3+)**
- launchd, `/health` integration, RT thread policy (MVP uses QoS only), BP/NEON, more codes, UNIX-socket control plane, any GPU work.

---

## 3. Acceptance criteria

| # | Criterion | How it's checked |
|---|---|---|
| M1 | **Kit-built decoder is optimal and works in-process.** `build/hgp13_ml.dylib` passes `dk verify`: frame-level ABI test, plus exact logical error rate equal to ML at p ∈ {10⁻³, 10⁻², 0.05, 0.1}. That beats today's `hgp_decoder` by 10–22% ([spikes/vs_default/RESULTS.md](spikes/vs_default/RESULTS.md)) | `dk verify hgp13_ml`; then `scripts/e2e.sh full --decoder build/hgp13_ml.dylib --decoder-symbol dk_hgp13_ml` exits 0 |
| M2 | **Raw shared-memory RTT measured.** p50/p99/max over 10⁶ rounds, spinning and parked | `spikes/dkshm/RESULTS.md`. Target ≤ 2 µs p50 spinning; reported, not gated |
| M3 | **Service mode passes e2e.** Stage C corrects I/X/Y/Z, stage B (control) still breaks, decoding served by dkd in another process | `scripts/e2e.sh full --transport dkshm` exits 0 with `--expect-served` passing: dkd `served` delta == shots × 26 |
| M4 | **Loud failure and recovery.** Killing dkd mid-run makes the program error within the 50 ms deadline. After a dkd restart the next run passes without restarting anything else | `scripts/e2e.sh service-drill` (kill → expect failure → restart → expect pass) |
| M5 | **Stays up across clients.** 5 fresh PennyLane processes run against one dkd; dkd's pid and uptime span all of them | `scripts/soak.sh 5 service` all green; summary shows one dkd pid |

Also reported (not gated): Backline shot time and per-round RTT for `memcpy` vs `dkshm`, logged to `results/e2e/runs.jsonl`.

---

## 4. Build steps

| Step | Deliverable | Est. |
|---|---|---|
| 1 | Spike 0c: backend plug-in + coprocessor question (go/no-go for the design in ARCHITECTURE §4 L3b) | ½ day |
| 2 | Spike 0d: shm RTT, spin vs park (M2) | ½ day |
| 3 | `dk` kit for `ml` (and `lut` for comparison) + hgp13, verify, in-process e2e (M1) | 2 days |
| 4 | `dkshm_layout.h`, `dkd`, controller backend + stub (M3) | 2 days |
| 5 | Deadline, generation and heartbeat checks; drill and soak presets (M4, M5); results into FINDINGS | 1 day |

About **6 days**. Steps 1–2 come first because they test the two riskiest assumptions: that Catalyst accepts our backend (R8/R9) and that the shm round trip is fast (R10). If 0c fails, the fallback is described under R9 in ARCHITECTURE §9, and I'll bring it to you before building further.

---

## 5. Track B alongside the MVP: GPU batch decoding

Not on the real-time path, so it isn't gated by M1–M5. **Update from measurement:** the CPU already does 205 M shots/s for hgp13 ([spikes/batch/RESULTS.md](spikes/batch/RESULTS.md)), so `dk sweep` starts on the CPU and the GPU criteria below wait until a BP decoder exists ([ROI.md](ROI.md) §4).

| # | Criterion | How it's checked |
|---|---|---|
| B-a | **Spike 0e:** shots/s on the CPU ✔ (48 M / 205 M per s); on the GPU (MLX) once BP exists | `spikes/batch/RESULTS.md` |
| B-b | **Bit-identical:** GPU corrections equal the kit-built CPU decoder's on 10⁸ syndromes | `dk verify --gpu hgp13_ml` |
| B-c | **A real result:** logical error rate curve for hgp13 over p ∈ [1e-3, 1e-1], 12 points × 10⁷ shots, both bases, with confidence intervals | `dk sweep` → `results/sweeps/hgp13_ml.jsonl` + plot |

Estimate: ½ day spike + 2–3 days for B1.

---

## 6. Risks specific to the MVP

| Risk | Mitigation |
|---|---|
| Catalyst rejects a stub coprocessor in service mode | Spike 0c first; fallbacks in ARCHITECTURE R9 |
| Our C++ backend doesn't match the release's ABI | Build with Apple clang + libc++ against `vendor/catalyst@v0.16.0b1` headers; 0c proves it |
| Spinning dkd workers burn a P-core each while idle | Park after `spin_us`; MVP runs one channel by default |
| Stale shm segments after a crash | Generation counter; dkd replaces segments on start; owner-pid reclaim |
