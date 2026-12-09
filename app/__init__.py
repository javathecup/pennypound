"""pennypound: PennyLane + Catalyst + Backline, laid out like Backline's demo 2.

The package is split by dependency so the core runs anywhere the quantum stack does
(this Mac, or the pennylane-lightning Docker image), and the HTTP layer is optional.

    core     needs pennylane, pennylane-catalyst, pennylane-lightning (and the stdlib)
      1. codes.py        the [[13,1,3]] code
      2. decoders.py     coprocessor functions: precompiled decoder libraries
      3. placement.py    controller + coprocessor + transport (Backline), or a plain simulator
      4. circuit.py      the circuit pieces, same names as upstream demo 2
      5. programs.py     compile once, cache, run
         jobs.py         circuit files + input files -> runs on disk
         cli.py          `pennypound` / `python -m app`
         obs.py          logging (stdlib only)
    api      needs fastapi, uvicorn, pydantic  (pip install -e '.[api]')
      6. main.py, models.py

Importing `app` itself loads nothing heavy; submodules pull in PennyLane only when imported.
"""
__version__ = "0.2.0"

# Versions of the quantum stack this package is built and tested against.
STACK = {"pennylane": "0.46.0b1", "pennylane-catalyst": "0.16.0b1", "pennylane-lightning": "0.46.0b1"}

CORE_MODULES = ("codes", "decoders", "placement", "circuit", "programs", "jobs", "cli", "obs")
API_MODULES = ("main", "models")

__all__ = ["__version__", "STACK", "CORE_MODULES", "API_MODULES"]
