"""qec13: Backline demo 2, the [[13,1,3]] code with an error on every data qubit, decoded mid-shot.

Returns the mean (Z, X) stabilizers: (1.0, 1.0) when every error was corrected.
With options decode=false it's the control: same circuit, no decoding, errors stay.
The gates live in app/circuit.py, under the same names as upstream demo 2.
"""
from app.circuit import make_encoded_decoded_circuit
from app.codes import N

NAME = "qec13"
PLACEMENT = {"backline": True, "decoder": "hgp", "device": "lightning.qubit", "wires": N + 1}


def program(dev, decode=True):
    return make_encoded_decoded_circuit(dev, decode=decode)


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
