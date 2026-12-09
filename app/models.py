"""Request and response shapes for the HTTP layer (main.py)."""
from typing import Literal

from pydantic import BaseModel, Field

Backend = Literal["lightning", "backline"]
DecoderName = Literal["hgp"]  # decoders that fit the [[13,1,3]] code in codes.py


class GHZRequest(BaseModel):
    n_qubits: int = Field(3, ge=2, le=20)
    shots: int = Field(10, ge=1, le=10_000)
    backend: Backend = "lightning"


class GHZResult(BaseModel):
    backend: Backend
    n_qubits: int
    shots: int
    samples: list[list[int]]
    counts: dict[str, int]


class QECRequest(BaseModel):
    errors: str = Field("IXYZ", pattern=r"^[IXYZ]{1,4}$", description="error kinds to inject, each on every data qubit in turn")
    decode: bool = Field(True, description="False runs the control: same circuit, no Backline, errors stay")
    decoder: DecoderName = "hgp"


class QECResult(BaseModel):
    decode: bool
    decoder: DecoderName | None
    stabilizers: dict[str, tuple[float, float]] = Field(description="error kind -> mean (Z, X) stabilizer")
    all_corrected: bool = Field(description="every value is 1.0")


class Health(BaseModel):
    versions: dict[str, str]
    backline_available: bool
    backline_detail: str
