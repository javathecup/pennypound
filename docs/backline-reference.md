# Backline reference (from the PennyLane demo)

Source: https://pennylane.ai/demos/backline, "How to use PennyLane and Backline for low-latency quantum error correction on GPUs and FPGAs" (Izaac, Malek, Lee, Szenes). The page is paraphrased here. The canonical code is at https://blog-assets.cloud.pennylane.ai/demos/backline/main/demo.py

## API surface

| Call | Purpose |
|---|---|
| `qp.device("lightning.qubit", wires=N)` | Simulator for the controller. Defaults to `null.qubit` if no device is given. |
| `qp.Controller(device=, name=, remote=, executor_options=, init_args=, hardware="fpga")` | Classical controller |
| `qp.Coprocessor(coprocessor_fn=, name=, remote=, endpoint=, executor_options=, hardware="gpu", init_args=)` | Decoder host |
| `qp.CoprocessorFunction(name, path_to_so)` | Registers a pre-compiled coprocessor function (demo 1) |
| `qp.Endpoint(host, port)` | RDMA connection between controller and coprocessor. This is separate from SSH. |
| `qp.Backline(controller=, coprocessors=[...], transport="memcpy"\|"rdma", qec_code="steane")` | Passed to `qp.qnode` instead of a device |
| `qp.backline.css_bp_decoder(Hx, Hz, postprocess="osd", num_iters=10, platform="hip:gfx90a:64")` | Belief-propagation decoder (Triton JIT), with OSD postprocessing |
| `qp.backline.triton_decoder((f_x, f_z), platform=...)` | Compiles your own `@triton.jit` decoder functions |
| `qp.backline.decode(syndrome, decoder_id=0\|1)` | Decodes inside the circuit. Expands to `get_session`, `stage_payload`, `post`, `collect`. |
| `qp.runtime_call` | Direct access to those runtime calls |

The remote `executor_options` include SSH host and user, an LLVM triple (`x86_64-unknown-linux-gnu` or aarch64 for the FPGA), sudo, a deploy bundle, an executor command (`numactl -N 0 -m 0 ./catalyst-executor`) and env (`LD_LIBRARY_PATH`).

## The four demos

1. **Local CPU→CPU.** Uses the pre-compiled Steane `.so` at `$CATALYST_ROOT/runtime/build/lib/libsteane_coprocessor_cpu.so`, with `memcpy` and `qec_code="steane"`. Runs a logical GHZ circuit. Every shot is all-0 or all-1.
2. **Remote CPU→GPU with a Python kernel.** Uses the [[13,1,3]] hypergraph-product qLDPC code: 13 data wires plus 1 reused ancilla (14 wires), with 6-row Hx and Hz matrices. Decoding is `css_bp_decoder` over RDMA, and encoding and decoding are written explicitly. The demo injects I/X/Y/Z errors per wire, extracts syndromes, decodes each basis, and corrects. It then checks `<mean Z stabilizer>` and `<mean X stabilizer>`, which should both be 1.0.
3. **Remote GPU↔FPGA with a pre-compiled kernel.** Uses an AMD Versal VPK120 controller and the `coprocessor_fn="gpu_steane_launcher"` alias. Runs GHZ with 1000 shots. RTT p50 is about 4.4 µs and p99 about 5.0 µs. The max is about 268 ms on a cold start.
4. **Your own Triton decoder.** A Steane 3-bit syndrome maps to 8 outcomes through a lookup table. The table is packed 4 bits per entry into a single `tl.constexpr` int and read by shifting and masking, with no memory reads. The same table works for X and Z. RTT p50 is about 4.75 µs.

## Codes

- **Steane [[7,1,3]]**: a CSS code built from the [7,4,3] Hamming code. It corrects any single-qubit error.
- **HGP [[13,1,3]]**: a qLDPC code decoded with BP on the Tanner graph, with OSD as fallback.

## Hardware for the full demos

AMD Instinct GPU (ROCm 6 or newer), an RDMA NIC (mlx5), and an AMD Versal Premium VPK120. Demo 1 needs none of these.
