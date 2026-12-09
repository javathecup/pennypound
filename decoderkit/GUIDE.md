# decoderkit: a guided tour

What the whole system does, with one concrete example followed from start to finish, and how you'd use each piece. Commands are marked **✔ works today** or **◻ planned** (decoderkit itself isn't built yet; see [MVP.md](MVP.md)).

---

## 1. The problem in one picture

A quantum computer makes errors. Quantum error correction (QEC) spreads one *logical* qubit across many physical qubits, so an error leaves a fingerprint, the **syndrome**, that you can measure without destroying the data. Something classical then has to look at the syndrome and say *"flip qubit 6"*, **while the quantum program is still running**. That something is the **decoder**.

```
   quantum side (simulator here)                      classical side (this Mac)
 ┌─────────────────────────────────┐   syndrome    ┌──────────────────────────┐
 │ 13 data qubits + 1 helper       │ ────────────► │ decoder                  │
 │ an error hits qubit 6           │   6 bits      │ "syndrome 0b010010 means │
 │ measure 6 checks → 0b010010     │               │  flip qubit 6"           │
 │ apply correction ◄──────────────┼───────────────┤                          │
 └─────────────────────────────────┘  correction   └──────────────────────────┘
                                       13 bits
```

**Backline** is PennyLane's plumbing for that round trip. **Catalyst** compiles the quantum program so the round trip happens inside the compiled code, not in Python. **decoderkit** is about the box on the right: building decoders, running them well on a Mac, and checking that they're right.

---

## 2. Following one shot (works today)

The demo circuit uses the [[13,1,3]] code: 13 physical qubits holding 1 logical qubit, correcting any single error. One shot:

| Step | What happens | Cost on this Mac [measured] |
|---|---|---|
| 1 | Encode logical \|0⟩ into 13 qubits | part of simulation |
| 2 | Inject an error, e.g. **X on qubit 6** | — |
| 3 | Measure the 6 Z-checks with a helper qubit → syndrome bits | simulation |
| 4 | `qp.backline.decode(syndrome, decoder_id=1)` packs the bits into a 16-byte frame and hands it to the coprocessor | |
| 5 | The decoder looks up the syndrome in a table → correction mask with bit 6 set | |
| 4+5 | Round trip, controller thread → decoder → back | **~0.84 µs** |
| 6 | Apply X on qubit 6; the stabilizers read 1.0 again (no error) | simulation |
| | That cycle runs 13 rounds × 2 bases = **26 decodes per shot** | decoding 21.9 µs of a **12.9 ms** shot |

If you turn decoding off (stage B, the "control"), the same error leaves the stabilizers at −0.333, broken. That contrast is how the test suite proves the decoder is really doing the work.

Run it yourself (✔ works today):

```bash
scripts/e2e.sh quick     # ~70 s: compile once, X and Z errors, corrected
scripts/e2e.sh full      # ~2.5 min: control vs Backline, all four errors, latency
```

What you'll see (abridged from the 2026-12-08 run):

```
sim       error X: stabilizers broken, as expected without a decoder  z_stab=-0.333
backline  error X: corrected                                          z_stab=1 x_stab=1
backline  transport round trip (echo, memcpy)                         p50_ns=841
backline  budget: decoding is a small slice of each shot              decode_pct=0.169
run1      run 1/1 PASS                                                checks=8 failed=0
```

The Python that wires it up (`demos/e2e.py`, ✔ works today):

```python
ctrl   = qp.Controller(name="cpu-controller", device=qp.device("lightning.qubit", wires=14))
fn     = qp.CoprocessorFunction("hgp_decoder", lib_path="demos/libhgp_decoder.dylib")
coproc = qp.Coprocessor(name="cpu-coproc", coprocessor_fn=fn)
dev    = qp.Backline(controller=ctrl, coprocessors=[coproc], transport="memcpy")
# then a @qp.qjit(capture=True, autograph=True) QNode on `dev` calls qp.backline.decode(...)
```

---

## 3. What's wrong with "today"

It works, but:

1. **The decoder is hand-written C.** A new code means new hand-written C. Our first version had the wrong function signature for this Catalyst release and **silently** returned wrong corrections.
2. **The decoder lives inside the PennyLane process.** When the script ends, so does the decoder. When we tried to run it in a separate long-lived process, 100,016 decode attempts failed and **Python still got a normal-looking result**.
3. **We can't easily evaluate a decoder.** Getting a logical error rate from the circuit simulator at 13 ms per shot takes hours per data point.

decoderkit's three tracks answer these three problems.

---

## 4. The three tracks, by example

```
                       codes/hgp13.py   (Hx, Hz, logicals: the code spec)
                                │
                          dk build (D)
              ┌─────────────────┼─────────────────────────┐
              ▼                 ▼                         ▼
   in-process decoder     same .dylib in dkd (C)    batch decoder (B)
   (Backline memcpy)      (Backline dkshm)          (CPU threads or GPU)
   one script at a time   long-running service      millions of shots, offline
   ~0.84 µs round trip    target ≤ 2 µs             205 M shots/s on CPU
```

### D: make decoders from a code spec (◻ planned, Phase 1)

```bash
dk build  --code hgp13 --algo ml       # → build/hgp13_ml.dylib, symbol dk_hgp13_ml (optimal lookup table)
dk verify hgp13_ml                     # frame-level ABI test + exact logical error rate == optimal
scripts/e2e.sh full --decoder decoderkit/build/hgp13_ml.dylib --decoder-symbol dk_hgp13_ml
```

Why bother, when the default Steane decoder exists? For Steane you shouldn't: it's already optimal. For other codes, the kit's ML table measurably beats both today's hand-written decoder and upstream's BP-OSD ([ROI.md](ROI.md) §1).

The `--decoder` flags already exist ✔, so a kit-built decoder slots into today's test suite unchanged. That's how we'll show it's a true replacement for `hgp_decoder.c`.

### C: keep a decoder running as a service (◻ planned, Phase 2 = MVP)

```bash
dkd --decoder decoderkit/build/hgp13_lut.dylib --name hgp13 --channels 4 &   # start once
dkd status                     # pid, uptime, served=0, heartbeat fresh
scripts/e2e.sh full --transport dkshm --expect-served   # decoding happens in dkd
dkd status                     # served=2600  (100 shots × 26 decodes)
```

What changes in the Python: only the coprocessor's backend, chosen through Catalyst's existing plug-in hook:

```python
coproc = qp.Coprocessor(name="cpu-coproc", coprocessor_fn=fn,
                        init_args={"backend_lib": ".../libcatalyst_transport_dkshm_coprocessor.dylib"})
ctrl   = qp.Controller(..., init_args={"backend_lib": ".../libcatalyst_transport_dkshm_controller.dylib",
                                       "config": "channel=hgp13.0"})
```

The exact shape of the coprocessor node in service mode is what spike 0c decides.

How the two processes talk, using a shared memory segment with one 128-byte cache line per message:

```
 PennyLane process                     /dk.hgp13.0 (shared memory)            dkd
 ────────────────                      ──────────────────────────            ───
 write frame, seq=n  ──────────────►   request slot [seq|value|id]  ───────► sees seq=n
                                                                             dk_decode(...)
 sees seq=n, read    ◄──────────────   reply slot   [seq|corr]      ◄─────── write corr, seq=n
 (or after 50 ms: raise, loudly)       header: generation, heartbeat, served
```

Kill `dkd` mid-run and the program fails within 50 ms with a clear error. Restart it and the next run passes. Those are acceptance criteria M4 and M5.

### B: evaluate decoders at scale (◻ planned; the CPU half is measured ✔)

```bash
dk sweep --code hgp13 --algo lut --p 1e-3:1e-1:12 --shots 1e7    # → results/sweeps/hgp13_lut.jsonl + plot
```

Each shot here samples random errors directly and skips the circuit simulation. That's a simpler noise model, and about a million times cheaper. Measured on the CPU alone: **205 M shots/s** with 10 threads, so the whole sweep above takes under a second ([spikes/batch/RESULTS.md](spikes/batch/RESULTS.md)). The GPU (Metal via MLX) earns its place later, when decoders get heavy (BP) or codes get big. See [ROI.md](ROI.md).

---

## 5. Which mode should I use?

| You want to… | Use | Status |
|---|---|---|
| Run a Backline program with a decoder, fastest | In-process (memcpy) | ✔ today |
| Try a new code without writing C | `dk build` + in-process | ◻ Phase 1 |
| Keep one decoder up while you run many scripts or notebooks | `dkd` + dkshm | ◻ MVP |
| Know for sure every decode happened | `dkd status` / `--expect-served` | ◻ MVP |
| Plot logical error rate vs physical error rate | `dk sweep` | ◻ (CPU numbers measured) |
| Decode on the GPU mid-shot | Not planned: ~230× slower than the CPU here | parked |

---

## 6. Where to read next

- [ROI.md](ROI.md): what each track costs and returns, and the recommended order.
- [MVP.md](MVP.md): the first build and its acceptance criteria.
- [ARCHITECTURE.md](ARCHITECTURE.md): layers, memory layout, roadmap, open decisions.
- [FINDINGS.md](FINDINGS.md): every measured fact behind the above.
