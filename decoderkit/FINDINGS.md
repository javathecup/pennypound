# Findings: Backline on an Apple MacBook Pro (M5)

Everything learned so far, each with its evidence. **[measured]** means run on this machine. **[source]** means read from Catalyst `v0.16.0b1` (the release in `.venv`), PennyLane `v0.46.0b1` or Backline `main@7cf53df`.

Last updated: 2026-12-08.

---

## 1. What runs natively today

| Capability | Status | Evidence |
|---|---|---|
| PennyLane (editable source) + Catalyst + Lightning on macOS arm64 | ✔ | `scripts/setup.sh`; `/health` |
| Backline `memcpy` transport, controller and coprocessor in one process | ✔ | The macOS Catalyst release ships `libcatalyst_transport_memcpy_{controller,coprocessor}.dylib` [measured] |
| Upstream CPU decoders (`libsteane_coprocessor_cpu`, `libecho_coprocessor_cpu`) | ✔ | Ship in the release; demo 1 runs [measured] |
| Our own C decoder as a Backline coprocessor function | ✔ | `demos/hgp_decoder.c`; e2e stage C corrects I/X/Y/Z [measured] |
| Backline round trip, memcpy + echo | **p50 ≈ 840–870 ns**, min ≈ 796 ns | `scripts/e2e.sh rtt`, soak runs [measured] |
| Demo-2 circuit ([[13,1,3]], 26 decodes per shot) | 13.2 ms per shot; decoding is 22 µs = **0.17%** | `scripts/e2e.sh full` [measured] |

## 2. Integration facts that shape any decoder

1. **The decoder signature differs between versions.** In b1 it's `size_t fn(in, in_len, out, out_cap, ctx)`, with `in` a 16-byte frame `{u64 value; u32 decoder_id; u32 seq}`. Catalyst `main` adds an `fn_id` argument. Building against the wrong one decodes garbage silently: X/Z corrections came back at −1/3 [measured].
2. **`ctx` is always `nullptr`** for per-message (CPU) decoders, so configuration has to be built into the library [source: `TransportCAPI.cpp`].
3. **Wire limit: 8 bytes each way**, at most 64 syndrome bits in and 64 correction bits out per call [source: `WireProtocol.hpp`, `decode.py`].
4. **Two coprocessor conventions:** `PerMessage` (a CPU function on the session's polling thread) and `LaunchOnce` (a GPU persistent kernel polling a host-mapped ring) [source].
5. **Backends are found by file name,** `libcatalyst_transport_<backend>_<role>.dylib`. `CATALYST_TRANSPORT_PATH` is searched first, and a node's `init_args["backend_lib"]` overrides the choice. The macOS release **ships no `memcpy_gpu`** library, so that slot is free [source: `frontend/catalyst/backline.py`].
6. **memcpy only pairs within one process:** an in-process registry passing a function pointer (`MemcpyLink`) [source].

## 3. The long-running executor test

Goal: keep a process running (e.g. under launchd) and run PennyLane against it.

| Step | Result [measured] |
|---|---|
| `catalyst-executor --bind=127.0.0.1:18810 --plugin=librt_transport --plugin=librt_capi` started by hand | ✔ listens; ships in the macOS release |
| Attach with `executor_options={"address": ...}` (Catalyst's **ATTACHED** mode, "something else launched it") | Compiling **needs `remote=True`**. Without it: `remote controller has no module tagged catalyst.backline_role = "controller"`. |
| With `remote=True` | ✔ compiles, runs in the executor, returns a result (first call 0.54 s) |
| Executor lifecycle | One child process per connection; the child exits on disconnect; the **listener survives** |
| Backline decode between the nodes | ✘ **100,016** `no session registered for role 0 key 'cpu-coproc'`. No round ran. |
| Visible to Python? | ✘ **No.** A normal-looking result came back. **Backline failures can be silent.** Health checks must verify that decodes actually happened. |

Conclusion: Backline already provides the long-running process (executor, ATTACHED mode). It lacks a **cross-process transport on macOS**. memcpy is in-process only, and RDMA needs Linux.

## 4. What AMD/NVIDIA + Linux provide that this Mac doesn't

| Backline relies on | AMD/NVIDIA on Linux | This Mac |
|---|---|---|
| GPU toolchain for decoders | HIP (ROCm 6+), CUDA 12.8+ through HIP; Triton `hip:`/`cuda:` platforms | Metal only; Triton has no Metal backend |
| Persistent GPU kernel polling host memory | Supported (system-scope atomics, host-mapped memory) | **Doesn't work as tested** (§6) |
| Transport between processes and machines | RDMA verbs (`cpu_verbs`, `gpu_verbs`, FPGA engine) | No verbs, no RDMA NIC |
| NIC → GPU direct (GPUDirect / peer memory) | Yes | n/a (unified memory makes it unnecessary on one machine) |
| Real-time tuning | `isolcpus`, `nohz_full`, core pinning, NUMA, real-time priority | QoS plus Mach real-time thread policy; **no pinning, no isolation** |
| FPGA controller (VPK120) | RoCE to the GPU host | n/a |

## 5. What can be replaced with Mac-native code

| Dependency | Mac-native replacement | Feasible | Performs? |
|---|---|---|---|
| RDMA between processes | **Shared-memory transport backend** (POSIX shm rings, same 16-byte frame), loaded via `backend_lib` | Yes: the guide's "new network IP" pattern | High expectation (cache-line handoff); unmeasured |
| HIP persistent GPU coprocessor | **Metal coprocessor** (in the free `memcpy_gpu` slot, or a bridge inside a CPU coprocessor function) | Yes, to write | Dispatch per request is measured at 193 µs p50; persistent is blocked (§6) |
| GPUDirect | Unified memory | Not needed | — |
| Triton GPU decoders | Metal shader **codegen** from decoderkit's tables, or MLX `metal_kernel` | Yes | Fine for batch work |
| Linux real-time tuning | `THREAD_TIME_CONSTRAINT_POLICY` plus QoS `USER_INTERACTIVE` | Partly | Jitter must be measured |
| Multi-machine RDMA, FPGA | TCP/Thunderbolt (tens of µs); none for FPGA | Not a real replacement | — |

## 6. Apple GPU on the real-time path: measured

Details and rerun script: [`spikes/metal/RESULTS.md`](spikes/metal/RESULTS.md).

- **Toolchain:** Metal works with only the Command Line Tools; runtime shader compile takes **45 ms**.
- **Dispatch per request:** correct, **p50 193 µs** (min 72 µs, p99 339 µs), about **230×** the CPU round trip.
- **Persistent kernel on unified memory:** GPU→CPU visibility during a running kernel works with device-scope fences (MSL 3.2). **CPU→GPU doesn't:** the running kernel never sees the CPU's second request. Backline's HIP `LaunchOnce` design depends on that direction, so it **doesn't carry over to Metal as-is**. Untested options are listed in the spike results (Metal 4 primitives, `MTLSharedEvent` chaining, buffer modes).

## 7. Consequences for decoderkit

1. **CPU decoders are the real-time baseline** and already pass end to end. Any accelerator has to beat 0.85 µs to matter for latency.
2. **The Apple GPU can join the Backline path today, but slowly** (about 200 µs per decode). A Metal bridge inside a coprocessor function was drafted as an MVP and then **dropped**: it adds no capability over the precompiled CPU decoder (same lookup, ~230× slower), and it bypasses Backline's GPU path rather than exercising it ([archive/MVP-metal-bridge.md](archive/MVP-metal-bridge.md)).
3. **The GPU wins on throughput** (batched decoding of many shots), not on per-shot latency, unless the persistent-kernel visibility problem is solved. This becomes **track B** (ARCHITECTURE L3c).
4. **A shared-memory transport** is what makes a long-running decoder service possible on macOS, and it's the highest-confidence native replacement.
5. **Health checks must be explicit:** count decodes actually served and fail loudly, because Backline can fail silently (§3).
6. **The 64-bit wire limit caps what a real-time accelerator can win.** Any decoder for ≤ 64 syndrome bits is trivially fast on a P-core, so on b1 no GPU design can beat the CPU on latency for any code.
7. **Transport backends are plugins** [source: `TransportBackend.h`, `Transport.hpp`, `frontend/catalyst/backline.py`]: a dylib exporting `CatalystTransportControllerFactory` / `CatalystTransportCoprocessorFactory(const char *config)`, chosen per node with `init_args={"backend_lib", "config"}`. The wheel ships no headers, so out-of-tree builds use `vendor/catalyst@v0.16.0b1`, and the C++ vtable interface must match the release's compiler and libc++. This is what makes the dkshm transport (track C) possible without forking Catalyst.

8. **CPU batch decoding is already fast** [measured, `spikes/batch/`]: sample → syndrome → `hgp_decoder` → logical check runs at 48 M shots/s on 1 thread and 205 M shots/s on 10. For a lookup-table decoder, GPU batch decoding (track B) has little to win; it's worth revisiting with BP or larger codes.

9. **Against the defaults** [measured, exact enumeration, `spikes/vs_default/`]:
   - Upstream's precompiled **Steane decoder is already optimal** (0.0% gap to maximum likelihood at every p; 0.87 ns per call). Nothing can beat it.
   - For demo 2's **[[13,1,3]]** code, our hand-written table is 10–22% worse than optimal: 15/64 syndromes are unfilled. Upstream's BP-OSD (10 iters, via `ldpc`) is 11–19% worse. **One exhaustively built ML table is optimal at every p** and still costs ~1 ns.
   - Upstream's `css_bp_decoder` exists in our PennyLane b1, but **only targets Triton `hip:`/`cuda:`**, so demo 2's decoder can't run on this Mac.

Direction chosen from these (2026-12-08): **C + D + B**; see [ARCHITECTURE.md](ARCHITECTURE.md) v0.3 and [MVP.md](MVP.md).
