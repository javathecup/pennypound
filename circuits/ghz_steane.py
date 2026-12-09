"""ghz_steane: Backline demo 1, a logical GHZ state that Catalyst encodes in the Steane code (qec_code="steane").

The controller defaults to null.qubit, as upstream does, which returns zeros by design: a run proves
the stack (compile, transport, Steane decoder) works, not the physics. Set device to lightning.qubit
for real samples.
"""
from app.circuit import make_ghz

NAME = "ghz_steane"
PLACEMENT = {"backline": True, "decoder": "steane", "device": "null.qubit", "wires": 3, "qec_code": "steane"}


def program(dev, n_qubits=3, shots=10):
    return make_ghz(dev, n_qubits, shots, backline=True)


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
