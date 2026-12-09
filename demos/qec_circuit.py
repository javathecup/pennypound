"""The QEC circuit now lives in app/circuit.py (one copy, same names as upstream demo 2).

This shim keeps the older demos/ API working:
  make_program(dev, correct=True|False)  ==  app.circuit.make_encoded_decoded_circuit(dev, decode=...)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.circuit import (  # noqa: E402,F401
    add_error,
    apply_correction,
    encode_logical_zero,
    extract_syndromes,
    logical_circuit,
    logical_H,
    logical_part,
    make_encoded_decoded_circuit,
    mean_stabilizer,
)


def make_program(dev, correct=True):
    return make_encoded_decoded_circuit(dev, decode=correct)
