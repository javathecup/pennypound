# decoderkit — architecture

A kit for **Backline-compatible QEC decoders on Apple Silicon, served by a long-running process on the Mac, with the GPU doing bulk decoding**. You describe a code and pick an algorithm. `dk` builds a verified decoder library from the code's tables, and the same library can be used in two ways:

- **in-process:** loaded directly by a PennyLane/Catalyst program over Backline's `memcpy` transport, which works today;
- **as a service:** hosted by `dkd`, a long-running decoder daemon that PennyLane programs in *other processes* reach through `dkshm`, a shared-memory Backline transport backend.

From the **same tables**, `dk` also generates a **Metal/MLX batch decoder** that decodes millions of sampled syndromes at once on the GPU. It's used for logical error rate sweeps, threshold studies and large-scale verification of the CPU decoders. It runs off the real-time path.

Status: **design draft v0.3**, built around three tracks: **C**, a shared-memory transport; **D**, fast CPU decoders for the real-time path; and **B**, GPU batch decoding for throughput work. This replaces v0.2's GPU-first MVP; see [FINDINGS.md](FINDINGS.md) §7 for why. Sections marked **[decide]** are open, each with my recommendation. Tags: **[measured]** means run on this machine. **[source]** means read from Catalyst `v0.16.0b1`, the release in `.venv`. **[unverified]** means a design assumption that a Phase 0 spike must check.

---

## 1. Goals and non-goals

**Goals**
1. **Code in, decoder out.** `dk build --code hgp13 --algo lut` produces a verified decoder library with no hand-written C.
2. **One artifact, two ways to host it.** The same `.dylib` works in-process (memcpy) and under `dkd` (dkshm). Nothing about the decoder depends on how it's hosted.
3. **A decoder service that stays up.** `dkd` runs under launchd, serves many PennyLane processes one after another, and survives client crashes. A client notices a dead or restarted daemon loudly, within a deadline.
4. **Real-time on the CPU.** At most 1 µs per decode inside the decoder. Round trip: in-process ≈ 0.85 µs [measured]; target dkshm ≤ 2 µs p50 [unverified].
5. **Use the Mac's hardware where it helps the real-time path:** P-cores, NEON, 128-byte cache-line handoff through unified memory, Mach real-time thread policy, and `os_sync_wait_on_address` for idle parking.
6. **Bulk evaluation.** `dk sweep` decodes ≥ 10⁷ sampled syndromes per point for logical error rate curves and verification. The CPU already does 205 M shots/s with the lookup-table decoder [measured, `spikes/batch/`], so the GPU (Metal/MLX) is used only where it beats that: heavy decoders (BP) and large codes.
7. **Explicit health.** Every decode is counted on the serving side, and clients can check that count. This addresses the silent-failure finding (FINDINGS §3).

**Non-goals (for now)**
- RDMA, FPGA, or multiple machines. dkshm serves processes on one Mac.
- **The GPU on the real-time path.** Parked: dispatch costs 193 µs, and the persistent kernel is blocked (FINDINGS §6). The GPU's role here is batch work (track B, L3c).
- The Neural Engine (no low-level access, millisecond latency).

---

## 2. Host baseline

| Item | Value | Source |
|---|---|---|
| Chip | Apple M5: 4 performance + 6 efficiency cores | [measured] |
| Memory | 32 GB unified; 16 KB pages; 128 B cache lines; 6 MB L2 | [measured] |
| Compilers | Apple clang (CLT), Swift 6.4.2, Rust (cargo) | [measured] |
| Quantum stack | PennyLane 0.46.0b1 (editable source), Catalyst 0.16.0b1, Lightning 0.46.0b1 | `.venv` |
| Backline memcpy round trip | p50 **840–870 ns**, min 796 ns | [measured] `scripts/e2e.sh rtt` |
| Demo-2 shot | p50 13.2 ms; 26 decodes = 22 µs (0.17%) | [measured] |
| Existing decoder | `demos/hgp_decoder.c`: [[13,1,3]] lookup table, b1 signature | in repo |
| GPU | 10-core Apple GPU, Metal 4; runtime shader compile 45 ms; MLX 0.32.5 working | [measured] |
| Metal per-dispatch overhead | p50 193 µs, so fine when one dispatch decodes 10⁶ syndromes, terrible for one | [measured] spikes/metal |

---

## 3. Integration constraints (Backline at v0.16.0b1)

### 3.1 Decoder functions [source: `Transport.hpp`, `TransportCAPI.cpp`]

- **PerMessage:** `size_t fn(const void *in, size_t in_len, void *out, size_t out_cap, void *ctx)`, called once per request on the coprocessor session's thread. `ctx` is always `nullptr`.
- Catalyst `main` adds an `fn_id` argument. A decoder built against the wrong signature decodes garbage without any error [measured]. Hence the version layer (L2).

### 3.2 Wire format [source: `WireProtocol.hpp`]

- Request frame: 16 bytes, packed, `{u64 value; u32 decoder_id; u32 seq_num}`. Reply: at most 8 bytes.
- **64 syndrome bits in and 64 correction bits out per call.** That's plenty for hgp13 and Steane. Larger codes need chunking or a newer Catalyst (R1).

### 3.3 Transport backends are plugins [source]

This is what makes C possible without forking Catalyst:

- A backend is a dylib that exports `CatalystTransportControllerFactory(const char *config)` and/or `CatalystTransportCoprocessorFactory(const char *config)`. Each returns a C++ `ControllerSession` / `CoprocessorSession` (`TransportBackend.h`, `Transport.hpp`).
- A controller session implements `connect → alloc_memory → exchange_keys → establish_channel → start`, then per round `write_data_slot → kick → collect`, then `stop`.
- Selecting one: a node's `init_args={"backend_lib": <path>, "config": <string>}` overrides the default lookup, and `config` is passed to the factory unchanged. `endpoint` adds `peer` and `oob_port` (`frontend/catalyst/backline.py:_node_dict`).
- **The wheel doesn't ship these headers.** Out-of-tree backends compile against `vendor/catalyst` checked out at `v0.16.0b1`. The interface is a C++ vtable, so the build must use the same compiler family and libc++ as the release (R8).

### 3.4 What memcpy does, and why it can't cross processes [source]

`CpuControllerSession` and `CpuCoprocessorSession` pair through an in-process registry keyed by `pair_key` (`MemcpyLink`). The coprocessor's thread busy-spins on the request and calls the decoder function directly. dkshm keeps the same shape, but puts the ring in POSIX shared memory and puts the serving thread in another process.

---

## 4. Unified architecture

```
           build time                                 run time
 ┌──────────────────────────────┐
 │ L0  Code spec  codes/*.py    │
 └──────────────┬───────────────┘
                │ dk build (codegen, clang -O3 -mcpu=native, dk verify)
 ┌──────────────▼───────────────┐
 │ L1  Decoder core   dk_core   │   uint64_t dk_decode(basis, syndrome)    pure C11
 │ L2  Adapters                 │   ├─ b1 PerMessage symbol (dk_<name>)    ← memcpy, in-process
 │     (same .dylib)            │   └─ dk_instance() + dk_info()           ← loaded by dkd
 └──────────────┬───────────────┘
                │
     ┌──────────┴─────────────────────────────────────────────┐
     │ L3  Hosting                                             │
     │                                                         │
     │  (a) in-process            (b) service                  │
     │  PennyLane process         PennyLane process     dkd (launchd)
     │  ┌───────────────────┐     ┌──────────────────┐  ┌───────────────────────┐
     │  │ Catalyst memcpy   │     │ Catalyst program │  │ worker thread per     │
     │  │ ctrl ↔ coproc     │     │ ctrl session =   │  │ channel: spin → park, │
     │  │ calls dk_<name>   │     │ libdk_shm_ctrl   │  │ RT policy, P-core QoS │
     │  └───────────────────┘     └────────┬─────────┘  │ calls dk_decode       │
     │                                     │ POSIX shm  └───────────┬───────────┘
     │                                     └── ring (128 B slots) ──┘
     └─────────────────────────────────────────────────────────┘
                │
 ┌──────────────▼───────────────────────────────────────────┐
 │ L3c Batch (GPU, offline)  same L0 tables → Metal kernel  │
 │     dk sweep: sample errors → syndromes → decode → LER   │
 │     MLX (mx.fast.metal_kernel), 10⁶–10⁷ shots per call   │
 └──────────────┬───────────────────────────────────────────┘
                │
 ┌──────────────▼───────────────┐
 │ L4  Tooling and operations   │  dk build/verify/bench · dkd start/status/stop ·
 │                              │  launchd plist · stats → app /health · e2e presets
 └──────────────────────────────┘
```

**Why C and D belong together.** D makes the decoders. C gives them a place to live outside the PennyLane process. Hosting them in `dkd` also fixes something in-process hosting can't: **we own the decode thread**. Inside Catalyst, the decode runs on Catalyst's spinning thread, and we can't set its scheduling policy or watch its latency. In `dkd`, the worker thread is ours. We can give it Mach real-time policy, park it when idle, count every decode, and measure jitter. That's where the Mac-specific tuning in D actually pays off.

**Where B fits.** Real-time decoding needs low latency per call, and the GPU loses there. Evaluating a decoder needs throughput: millions of shots per noise rate. A CPU loop handles that slowly, and the GPU handles it well. B shares L0 and the codegen tables with D, so one code spec produces a real-time CPU decoder and a batch GPU decoder that must agree bit for bit. B is also how `dk verify` scales its agreement check from 10⁶ to 10⁸ samples.

### L0: Code spec

One Python module per code (`Hx`, `Hz`, `LX`, `LZ`, `n`, `d`, `name`). `demos/codes.py` becomes `codes/hgp13.py`. Validated before use: `Hx·Hzᵀ = 0`, logicals commute correctly, and the distance is brute-forced for small n.

### L1: Decoder core

```c
typedef struct dk_decoder dk_decoder;                 // opaque, tables baked in by codegen
const dk_decoder *dk_instance(void);
uint64_t dk_decode(const dk_decoder *d, int basis /*0: X-syn→Z-corr, 1: Z-syn→X-corr*/, uint64_t syndrome);
```

- Plain C11. No Backline types, no allocation on the decode path, tables aligned to 128 B, working set within L2.
- Algorithms, in order:
  - **`ml` (Phase 1, default for small codes):** a maximum-likelihood lookup table, built by enumerating all 2ⁿ errors per basis at build time. For hgp13 it's optimal at every p from 10⁻³ to 10⁻¹, and it beats our hand-written table by 10–22% and BP-OSD by 11–19% on logical error rate, at the same ~1 ns per call [measured, `spikes/vs_default/`]. Practical up to n ≈ 20–25.
  - `lut`: minimum-weight table (what `hgp_decoder.c` approximates), kept for comparison.
  - `bp` scalar, then bit-sliced NEON (`veor`/`vcnt`) → `bposd` (wrapping `ldpc`) / `mwpm` (wrapping PyMatching), for codes too large to enumerate.

### L2: Adapters (in the same `.dylib`)

| Adapter | Exported symbol | Used by |
|---|---|---|
| b1 PerMessage | `dk_<name>` with the b1 signature (§3.1) | Catalyst memcpy, through `--decoder-symbol` |
| Service | `dk_instance`, `dk_decode`, `dk_info()` → `{name, abi, code, sha, n_checks}` | `dkd` via `dlopen` |
| `main` signature | built with `--abi main` | future Catalyst |

Tests always call through the **frame layout the runtime uses**, so a signature mismatch fails in testing rather than silently miscorrecting.

### L3a: In-process hosting (exists today)

`qp.CoprocessorFunction` points at the `dk_<name>` symbol, with `transport="memcpy"`. That's how `demos/hgp_decoder` runs now. This mode stays the **latency baseline** and the fallback.

### L3b: Service hosting: `dkshm` + `dkd`

**Shared-memory segment** (`/dk.<channel>`, `shm_open` + `mmap`, 16 KB aligned):

```
header (one 128 B line, read-mostly)
  magic "DKSHM1" · layout_version · abi ("b1") · ring_slots (power of 2)
  generation (incremented on each dkd start) · dkd_pid · decoder_sha · owner_pid (claim via CAS)
stats line (128 B, written only by dkd)       heartbeat_ns · served · errors · last_decode_ns
request ring:  slots × 128 B   { atomic u64 seq; Payload frame(16 B); pad }   written by the client
reply ring:    slots × 128 B   { atomic u64 seq; u64 value; u32 len; pad }    written by dkd
```

- One slot per cache line, and each line has a single writer. A round costs two cache-line transfers between cores. That's why the target is low single-digit µs [unverified, spike 0d].
- **SPSC per channel:** each client process claims one channel (`owner_pid` CAS; a stale owner is reclaimed if `kill(pid,0)` fails). `dkd` creates N channels at startup.

**Client side: `libcatalyst_transport_dkshm_controller.dylib`** (C++, a `ControllerSession`):
- `connect`: opens `/dk.<channel>` from `config`, checks magic, layout and ABI, claims ownership, and records `generation`.
- `write_data_slot` + `kick`: writes the frame, then a release-store of `seq`. If dkd is parked, it wakes it (`os_sync_wake_by_address_any`, shared).
- `collect`: spins on the reply `seq` with a **deadline** (default 50 ms). If the deadline passes, the heartbeat is stale, or `generation` changed, it returns an error. **Failure is loud.**
- `last_rtt_ns` is implemented, so `bench_rtt.py` works unchanged.

**Coprocessor node in the placement:** the Backline program still declares a coprocessor. In service mode its `backend_lib` points at a **stub** coprocessor backend whose session is a no-op, because the serving happens in dkd. Whether Catalyst accepts this, or the coprocessor should instead be marked `remote` with an endpoint, is the main thing spike 0c settles [unverified].

**Server: `dkd`** (C, one binary):
- `dkd --decoder build/hgp13_lut.dylib --channels 4 --name hgp13`: `dlopen`s the decoder, checks `dk_info`, creates the segments and starts one worker thread per channel.
- Worker loop: spin on request `seq` for up to `spin_us`, then park with `os_sync_wait_on_address` (shared). On a request it calls `dk_decode`, writes the reply, increments `served`, and updates the heartbeat.
- Thread setup: QoS `USER_INTERACTIVE` plus `THREAD_TIME_CONSTRAINT_POLICY` (period/computation/constraint configurable). Jitter is measured, not assumed.
- Control: `dkd status` reads the shared stats lines (no socket needed). SIGTERM stops cleanly and unlinks the segments. On start, any old segments are replaced and `generation` goes up, so existing clients fail loudly instead of hanging.
- Runs under **launchd** (`~/Library/LaunchAgents/ai.pennypound.dkd.plist`, `KeepAlive`). The FastAPI `/health` reports dkd state from the stats line.

### L3c: Batch decoding on the GPU (track B)

**Pipeline, all on the GPU, one MLX call per chunk:**

```
 sample errors (Bernoulli p per qubit, per basis)   mx.random → uint32/uint64 bit-packed error words
 syndrome = H · e  (mod 2)                          AND + popcount parity per check row (bit-packed)
 correction = decode(syndrome)                      generated Metal kernel: lut gather → later BP
 residual = e ⊕ correction                          XOR
 logical failure = parity(residual · L) ≠ 0         AND + popcount
 reduce → failures per (p, basis)                   mx.sum
```

- **Kernels come from codegen.** `dk build --target metal-batch` writes Metal source with the same LUT or BP tables as the C core, wrapped as `mx.fast.metal_kernel`. Runtime compile (≈45 ms) happens once per process.
- **Bit-packed throughout.** One `uint64` per shot per basis for codes ≤ 64 qubits, matching the wire format (§3.2), so CPU and GPU decoders see identical inputs.
- **Chunking.** Shots are decoded in chunks of 2²⁰–2²⁴ to hide dispatch overhead (193 µs per dispatch is irrelevant against a million decodes) and bound memory. Unified memory means results are read without copies.
- **Reproducible.** Seeded per chunk (`seed, p, chunk_idx`), so a sweep can be resumed or re-run and any failing shot can be replayed on the CPU decoder.
- **Cross-check mode.** `dk verify --gpu` runs the same syndromes through the CPU decoder (multithreaded across P+E cores via the service adapter) and the GPU kernel, and requires identical corrections. B checks D, and D checks B.
- **Later algorithms:** BP on the GPU (one thread per shot, check and variable updates in threadgroup memory) is where the GPU's advantage grows, because BP is compute-heavy and LUT is a single memory load.

What B **does not** do: sit on the Backline path. It never calls into Catalyst. Its output is numbers (logical error rates, thresholds, agreement counts) written to `results/sweeps/`.

### L4: Tooling

- `dk build --code <spec> --algo <a> [--abi b1]` → `build/<name>.dylib` plus a `manifest.json` entry (code, algo, abi, symbol, sha256, verify result, bench numbers).
- `dk verify <name>`: exhaustive up to weight t; agreement with a Python reference on 10⁶ samples; Monte Carlo logical error rate. All calls go through the runtime frame layout.
- `dk sweep --code <spec> --algo <a> --p 1e-3:1e-1:12 --shots 1e7 [--device gpu|cpu]`: logical error rate per p and basis, with Wilson intervals; writes JSONL plus a plot to `results/sweeps/`. Logs throughput (shots/s) through `app/obs.py`.
- `dk bench <name>`: ns per call in-process; then `scripts/e2e.sh` with `--transport memcpy` and `--transport dkshm` for the end-to-end comparison.
- `e2e.py` gains `--transport {memcpy,dkshm}` and `--expect-served` (reads dkd's `served` before and after a run and requires the difference to equal `shots × decodes_per_shot`).

---

## 5. Data flow (service mode)

```
 PennyLane process (controller thread)              dkd worker thread (P-core, RT policy)
 ─────────────────────────────────────              ─────────────────────────────────────
 qp.backline.decode(syn, decoder_id)
   write_data_slot: frame → req[i]
   kick: req[i].seq = n (release)  ──cache line──►  sees seq == n (acquire) [or woken from park]
                                                    corr = dk_decode(inst, id, value)
                                    ◄──cache line──  rep[i] = corr; rep[i].seq = n (release); served++
   collect: spin rep[i].seq == n  (deadline 50 ms, generation and heartbeat checked)
```

---

## 6. Apple-specific choices

| Mechanism | Use | Status |
|---|---|---|
| Unified memory and 128 B cache lines | One slot per line, single writer per line | Design; spike 0d measures it |
| `os_sync_wait_on_address` / `wake_by_address_any` with the shared flag (macOS 14.4+) | Park dkd workers when idle instead of burning a core; the client wakes them | [unverified]: check cross-process behaviour and wake latency in 0d |
| `THREAD_TIME_CONSTRAINT_POLICY` + QoS `USER_INTERACTIVE` | Keep the decode thread on a P-core and preempt less | Phase 3; p99 measured before and after |
| NEON bit-slicing | BP over 64-bit lanes | Phase 4 |
| launchd `KeepAlive` | Service lifecycle | Phase 3 |
| Metal / MLX (`mx.fast.metal_kernel`) | **Batch** decoding (track B): LER sweeps, threshold studies, 10⁸-sample cross-checks | Spike 0e, then Phase B1; real-time GPU parked |
| Accelerate / multithreaded NEON | CPU baseline for batch throughput, so B's speedup is measured honestly | Phase B1 |

---

## 7. Directory layout

```
decoderkit/
  ARCHITECTURE.md  MVP.md  FINDINGS.md  README.md
  codes/                 L0: hgp13.py, steane7.py, surface_d3.py
  dk/                    Python: cli.py codegen.py verify.py bench.py reference.py manifest.py
  core/                  L1: dk_core.h, algos/lut.c, algos/bp.c
  abi/                   L2: dk_abi_b1.c, dk_abi_main.c, dk_service.c
  batch/                 L3c: sweep.py (MLX driver), sampling.py, kernels/ (generated .metal source)
  transport/dkshm/       L3b client: dkshm_layout.h (shared with dkd), controller.cpp, coproc_stub.cpp
  dkd/                   L3b server: dkd.c, launchd/ai.pennypound.dkd.plist
  spikes/                0c, 0d, metal/ (archived GPU experiments)
  archive/               superseded plans (MVP-metal-bridge.md)
  build/                 generated .c, .dylib, manifest.json   (gitignored)
  tests/                 pytest: spec, exhaustive, frame ABI, dkshm protocol (crash/restart)
```

---

## 8. Roadmap

| Phase | Deliverable | Exit criteria | Size |
|---|---|---|---|
| **0c. Backend plug-in spike** | A minimal out-of-tree controller backend (wrapping memcpy behaviour) loaded via `init_args.backend_lib` + `config`; find out what the coprocessor node needs in service mode | Catalyst compiles and runs a program with our backend; config string arrives; coprocessor question answered | ½ day |
| **0d. Shared-memory round trip spike** | Two plain C processes, 128 B slot ring, spin and park variants | p50/p99/max RTT over 10⁶ rounds, spinning vs parked; written to `spikes/dkshm/RESULTS.md` | ½ day |
| **1. CPU decoder kit (D)** | L0 specs, `lut` codegen, b1 + service adapters, `dk build/verify/bench`; hgp13 rebuilt through the kit | `dk verify` green; `scripts/e2e.sh full --decoder build/hgp13_lut.dylib` passes; ≤ 1 µs per call | 2–3 days |
| **2. dkshm + dkd (C) = MVP** | Controller backend, coprocessor stub, `dkd`, e2e `--transport dkshm --expect-served` | [MVP.md](MVP.md) M1–M5 | 3–4 days |
| **3. Robustness** | launchd, `dkd status`, `/health` integration, RT thread policy, jitter soak | 1 h soak: zero failures, p99 reported; kill/restart drill passes | 2 days |
| **4. Real decoders** | `bp` scalar → NEON, Steane and surface d=3 specs, `bposd`/`mwpm` wrappers | Each passes verify; table of algorithms × codes × hosting modes | 1–2 weeks |
| **0e. Batch throughput spike (B)** | CPU half ✔: 48 M shots/s (1 thread), 205 M (10) [measured]. GPU half (MLX) deferred until BP exists | `spikes/batch/RESULTS.md` | CPU half done |
| **B1. Batch decoding (B)** | `dk build --target metal-batch`, `dk sweep`, `dk verify --gpu` cross-check; hgp13 and Steane | LER curve for hgp13 over p ∈ [1e-3, 1e-1] at 10⁷ shots/point; GPU vs CPU agreement on 10⁸ syndromes; throughput table | 2–3 days |
| **B2. GPU BP** | BP kernel for batch, compared with CPU BP from Phase 4 | Agreement within BP's iteration semantics; throughput vs CPU | 3–5 days |
| Later | Real-time GPU only if the open Metal options in `spikes/metal/RESULTS.md` change the picture | — | — |

Track B depends only on Phase 1 (L0 specs and codegen), so it can run in parallel with Phase 2.

---

## 9. Risks

| # | Risk | Mitigation |
|---|---|---|
| R1 | 64-bit wire limit | Fine for planned codes up to d=3 surface; chunking in L2 later |
| R2 | Signature drift across Catalyst versions | Version layer, frame-level tests, version recorded in manifest and shm header |
| R3 | No core pinning on macOS | RT policy and QoS in dkd; report p99 rather than hide it |
| R8 | **C++ vtable ABI**: our backend must match how the release was built (libc++, compiler) | Build with Apple clang + libc++ like the wheel; spike 0c proves it; headers from `vendor/catalyst@v0.16.0b1` |
| R9 | Catalyst may not accept a stub coprocessor in service mode | Spike 0c first; fallbacks: mark the coprocessor `remote`, or have the controller backend ignore the coprocessor |
| R10 | Cross-process `os_sync_wait_on_address` might not behave as documented | Spike 0d; fallback is spin-only with a configurable idle sleep |
| R11 | A crashed client leaves a channel claimed | `owner_pid` liveness check on claim; `dkd status --reap` |
| R12 | GPU batch throughput doesn't beat a multithreaded CPU loop for a LUT decoder | **Confirmed likely** by the CPU half of 0e: 205 M shots/s [measured]. `dk sweep` runs on the CPU first; the GPU path waits for BP (B2) |
| R13 | MLX random or kernel semantics differ from the CPU reference | Seeded replay on the CPU; bit-identical agreement check is part of exit criteria |
| R6 | Beta upstream (b1) | Pin in `setup.sh`; one version layer per release |

---

## 10. Open decisions (yours to make)

| ID | Question | My recommendation |
|---|---|---|
| D1 | Real-time GPU? | **Parked.** Revisit only if a Metal option from the spike list changes the numbers. The GPU's job is batch (B). |
| D2 | Install Xcode for offline `.metallib`? | Not needed: MLX compiles at runtime, once per sweep |
| D9 | MLX or raw Metal (metal-cpp) for batch? | **MLX** (`mx.fast.metal_kernel`): Python-driven, already installed, sampling and reductions for free. Raw Metal only if profiling shows MLX overhead matters |
| D10 | When does B happen? | **CPU `dk sweep` after Phase 1** (cheap); **GPU work after BP exists** (Phase 4), per [ROI.md](ROI.md) |
| D3 | Language for core, dkd and backend | **C11** for core and dkd; **C++** only for the backend (the interface is C++); Rust is a fine alternative for dkd if you prefer |
| D4 | Code order | hgp13 → Steane [[7,1,3]] → surface d=3 |
| D5 | Keep decoderkit in pennypound? | Yes until the L1/L2 and shm layout are stable |
| D6 | Control plane: static channels from the CLI vs a UNIX socket handing out channels | **Static channels** for the MVP; a socket only if many short-lived clients appear |
| D7 | Idle strategy for dkd workers | **Spin for `spin_us` (default 200 µs), then park**, with spin-only as a flag; decide after 0d numbers |
| D8 | Many decoders in one dkd, or one dkd per decoder | **One decoder per dkd instance** for the MVP; multi-decoder later through `decoder_id` ranges |

---

## 11. Working together

- Order (see [ROI.md](ROI.md)): Phase 1 (D) first; spikes 0c and 0d before committing to C; CPU `dk sweep` once the kit exists; GPU batch only after BP.
- Every phase ends with numbers from this machine, logged through `app/obs.py` into `results/`.
- Rules: `dk verify` before any benchmark; no allocation on decode paths; every measured claim is tagged with how it was obtained; failures are loud.
