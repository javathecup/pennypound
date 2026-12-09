"""Part 6 of 6: the HTTP layer, PennyLane + Catalyst + Backline over FastAPI.

The app is laid out in the same order as upstream's demo 2
(https://github.com/PennyLaneAI/backline/blob/main/demos/demo_2_remote_cpu_to_remote_gpu_triton.py):

    demo 2                                     this app
    ─────────────────────────────────────────  ─────────────────────────────────────────────
    import pennylane2 as qp                    import pennylane as qp  (b1 release; matches the Catalyst wheel)
    from codes import AUX, Hx, Hz, ...         1. app/codes.py       the [[13,1,3]] code
    css_bp_decoder(Hx, Hz, platform="hip:..")  2. app/decoders.py    precompiled CPU decoders (no Triton on macOS)
    from placement import REMOTE_*             3. app/placement.py   controller + coprocessor + transport, local memcpy
    ctrl / coproc / dev = qp.Backline(...)
    def encode_logical_zero(): ...             4. app/circuit.py     same functions, same names
    @qp.qjit ... encoded_decoded_circuit
    for error_kind ...: print(...)             5. app/programs.py    compile once, cache, run, return numbers
                                               6. app/main.py        these routes

Routes:
    GET  /health          versions, and whether Backline and every decoder library are present
    GET  /setup           the working parts in words: code, decoders, placement
    POST /circuits/qec    demo 2: inject I/X/Y/Z on every qubit, decode over Backline, report stabilizers
    POST /circuits/ghz    demo 1: GHZ, plain or Steane-encoded over Backline

The first call per configuration compiles through Catalyst (about 60 s for /circuits/qec).
"""
import time
import uuid
from collections import Counter

from fastapi import FastAPI, HTTPException, Request

from . import placement, programs
from .codes import Hx, Hz, LX, LZ, N
from .decoders import DECODERS
from .models import GHZRequest, GHZResult, Health, QECRequest, QECResult
from .obs import get, setup

setup()
log = get("api")
app = FastAPI(title="pennypound", description="PennyLane + Catalyst + Backline over HTTP, laid out like Backline demo 2")


@app.middleware("http")
async def access_log(request: Request, call_next):
    rid = request.headers.get("x-request-id", uuid.uuid4().hex[:8])
    t = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.error("request crashed", rid=rid, method=request.method, path=request.url.path, exc_info=True)
        raise
    response.headers["x-request-id"] = rid
    log.info("request", rid=rid, method=request.method, path=request.url.path,
             status=response.status_code, ms=(time.perf_counter() - t) * 1e3)
    return response


@app.get("/health", response_model=Health)
def health() -> Health:
    ok, detail = programs.backline_status()
    return Health(versions=programs.versions(), backline_available=ok, backline_detail=detail)


@app.get("/setup")
def setup_info() -> dict:
    """Every working part of the demo 2 setup, as it's configured on this machine."""
    return {
        "1_code": {"name": "[[13,1,3]] hypergraph product", "data_qubits": N, "aux_qubits": 1,
                   "z_checks": len(Hz), "x_checks": len(Hx), "logical_x": LX, "logical_z": LZ},
        "2_decoders": {d.name: {"symbol": d.symbol, "code": d.code, "about": d.about,
                                "lib": str(d.lib), "available": d.available()} for d in DECODERS.values()},
        "3_placement": placement.describe(DECODERS["hgp"]),
        "4_circuit": {"per_shot": {"qec_rounds": N, "decodes": 2 * N, "mid_circuit_measurements": N * (len(Hz) + len(Hx))},
                      "decoder_ids": {"0": "X syndrome -> Z correction", "1": "Z syndrome -> X correction"}},
    }


@app.post("/circuits/qec", response_model=QECResult)
def qec(req: QECRequest) -> QECResult:
    try:
        stabilizers = programs.run_qec(req.decoder, req.errors, req.decode)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return QECResult(decode=req.decode, decoder=req.decoder if req.decode else None, stabilizers=stabilizers,
                     all_corrected=all(v == 1.0 for zx in stabilizers.values() for v in zx))


@app.post("/circuits/ghz", response_model=GHZResult)
def ghz(req: GHZRequest) -> GHZResult:
    try:
        samples = programs.run_ghz(req.backend, req.n_qubits, req.shots)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    counts = Counter("".join(map(str, row)) for row in samples)
    return GHZResult(**req.model_dump(), samples=samples, counts=dict(counts))
