"""qs_dynamic_wires: wires computed from runtime arguments, inside compiled code.

Which qubits the gates act on, and which one is measured, are arguments of the compiled
function, so one compiled program serves every wire choice.
"""
import pennylane as qp
from catalyst import qjit

NAME = "qs_dynamic_wires"
PLACEMENT = {"device": "auto", "wires": 5}


def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(x, a, b):
        qp.RX(x, wires=a + 1)
        qp.RY(x / 2, wires=b)
        qp.CNOT(wires=[a + 1, b])
        return qp.probs(wires=[a + 1])

    return circuit


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
