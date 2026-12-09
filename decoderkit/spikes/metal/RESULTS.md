# Metal spike results: Apple M5, macOS (Darwin 27), Command Line Tools only (no Xcode)

Measured on 2026-12-08. Rerun all of them with `./run.sh`.

## 1. Toolchain: works without Xcode

- Objective-C++ builds against `Metal.framework`/`Foundation.framework` with plain `clang++ -fobjc-arc`.
- `MTLCreateSystemDefaultDevice()` returns "Apple M5", with `hasUnifiedMemory = 1` and max 1024 threads per threadgroup.
- Runtime shader compile (`newLibraryWithSource`) takes **45 ms** for a small kernel. Do it when the library loads, never on the decode path.

## 2. Dispatch per request (`dispatch_latency.mm`)

Each syndrome gets one command buffer: encode, commit, `waitUntilCompleted`. The kernel does a 64-entry table lookup. 2,000 samples, the first 200 dropped as warmup:

| min | p50 | p99 |
|---|---|---|
| 71.5 µs | **193.2 µs** | 338.8 µs |

The results were correct for every sample. The p50 is **about 230×** the Backline memcpy round trip with a CPU decoder (0.85 µs). It works, but it's too slow for real-time decoding of codes this small.

## 3. Persistent kernel polling unified memory (`persistent_*.mm`)

One GPU thread loops: wait for the CPU to write `req_seq = r+1` into a `MTLStorageModeShared` buffer, look up the reply, write it, then publish `reply_seq = r+1`. The CPU spins on `reply_seq` with a 200 ms (later 3 s) deadline. The kernel has a spin cap, so it always exits.

| Variant | What happened | Meaning |
|---|---|---|
| `persistent_relaxed`: relaxed atomics only | CPU timed out on **round 0**. After the command buffer finished: `served=1`, `reply_seq=1`, `status=1` (spin cap hit). | The GPU saw request 1 and replied, but the **CPU didn't see the GPU's writes until the command buffer completed**. |
| fences after the GPU stores (`atomic_thread_fence(mem_device, seq_cst, thread_scope_device)`) plus `coherent(device)`, MSL 3.2 | Round 0 **completed mid-kernel**; timed out on **round 1** | GPU→CPU visibility during a running kernel works with fences. **CPU→GPU doesn't**: the GPU never saw the second request. The first was probably only visible because it was written before the kernel started. |
| `persistent_fenced`: the above plus a fence inside the GPU's polling loop | Same: timeout on round 1 | The device-scope fence doesn't make later CPU stores visible to a running kernel |

**Conclusion so far:** on this machine, with MSL 3.2 device-scope fences on shared-storage buffers, a persistent Metal kernel **can't receive new requests from the CPU while it runs**. Backline's HIP GPU coprocessor depends on exactly this, so the design doesn't carry over to Metal as-is.

**Not tried yet** (next steps for the real-time GPU track):
- Metal 4 additions, such as any system-scope memory ordering or new synchronization primitives.
- `MTLSharedEvent` signaled by the CPU and waited on by the GPU between short dispatches: "chained dispatches" instead of one persistent kernel.
- Other buffer options: `MTLResourceHazardTrackingModeUntracked`, a write-combined CPU cache mode, or private storage plus blit.
- Several threadgroups, with one dedicated to polling.
