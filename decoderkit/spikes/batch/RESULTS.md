# Batch decoding: CPU baseline (track B, spike 0e, CPU half)

Measured 2026-12-08 on the Apple M5 (4P + 6E). Rerun with `./run.sh`.

What runs per shot: sample i.i.d. X errors on 13 qubits at p = 0.05 → Z syndrome (6 bit-packed parity checks) → `hgp_decoder` (the real b1 function, called through the 16-byte frame) → residual · LZ parity. This is **code-capacity noise**, not the circuit-level noise the Backline demo simulates.

| Threads | Time for 10⁷ shots | Throughput | Logical error rate |
|---|---|---|---|
| 1 | 0.207 s | **48 M shots/s** | 0.0459 |
| 4 | 0.059 s | 170 M shots/s | 0.0460 |
| 10 | 0.049 s | **205 M shots/s** | 0.0460 |

**What this means for track B:**
- With a lookup-table decoder on a 13-qubit code, the CPU already does a 12-point × 10⁷-shot sweep in about **0.6–2.5 s**. A GPU can't save meaningful time here.
- The GPU half of spike 0e (MLX) isn't needed to make that call. It becomes worth measuring once decoding is compute-heavy (BP, BP-OSD) or codes are much larger.
- By contrast, the full circuit simulation in `scripts/e2e.sh` costs ~13 ms per shot. 10⁷ shots would take about **36 hours**. Bulk sampling is a different (simpler) noise model, which is why it's 10⁶× cheaper.
