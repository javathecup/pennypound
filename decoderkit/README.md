# decoderkit

**Purpose:** build, run and evaluate quantum error correction **decoders** on an Apple Silicon Mac, for PennyLane programs that use Backline to decode mid-circuit.

A decoder is the classical code that reads an error fingerprint (the *syndrome*) and says which qubits to fix, while the quantum program is still running. Today this repo has one hand-written decoder that works ([GUIDE.md](GUIDE.md) §2). decoderkit turns that into a system:

| Track | Problem it solves | Status |
|---|---|---|
| **D**: `dk build` / `dk verify` | Decoders are hand-written and fail *silently* when wrong | ◻ planned (Phase 1) |
| **C**: `dkd` + `dkshm` | The decoder dies with each script; cross-process decoding failed silently | ◻ planned (MVP) |
| **B**: `dk sweep` (CPU, later GPU) | Evaluating a decoder through the circuit simulator takes hours | CPU baseline measured; GPU deferred |

**Start here:** [GUIDE.md](GUIDE.md), a walkthrough of one shot, the three tracks by example, and which mode to use.

| Doc | What's in it |
|---|---|
| [GUIDE.md](GUIDE.md) | Illustrated tour: the problem, one shot end to end, how to use each piece |
| [ROI.md](ROI.md) | Does it beat Backline's default decoders? Cost vs return per track, recommended order |
| [MVP.md](MVP.md) | **Next build:** kit-built hgp13 + decoder service (M1–M5), plus track B criteria |
| [ARCHITECTURE.md](ARCHITECTURE.md) | v0.3 design: layers, shared-memory layout, dkd, batch pipeline, roadmap, decisions D1–D10 |
| [FINDINGS.md](FINDINGS.md) | Every measured or source-read fact behind the above |
| [spikes/](spikes/) | `vs_default/` (vs Steane precompiled and BP-OSD), `batch/` (CPU batch baseline), `metal/` (why real-time GPU is parked) |
| [archive/](archive/) | Superseded plans |

**Status (2026-12-08):**
- ✔ PennyLane + Catalyst + Backline run on this Mac: `scripts/e2e.sh full` passes 8/8 (I/X/Y/Z corrected, 841 ns round trip).
- ✔ Transport plug-in interface confirmed from Catalyst source.
- ✔ CPU batch baseline: 205 M shots/s (10 threads). A GPU doesn't pay for the lookup-table decoder.
- ✔ Compared against the defaults ([spikes/vs_default/](spikes/vs_default/RESULTS.md)): the precompiled Steane decoder is already optimal; for [[13,1,3]], an ML table would cut logical errors 10–22% vs today's decoder and 11–19% vs upstream's BP-OSD, at the same ~1 ns.
- ◻ Nothing in decoderkit is built yet. Recommended next: Phase 1 (D), then spikes 0c/0d ([ROI.md](ROI.md) §6).
