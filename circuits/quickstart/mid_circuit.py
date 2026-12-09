"""qs_mid_circuit: catalyst.measure, a mid-circuit measurement inside compiled code.

RX(x) then measure: x = pi always gives 1 (True), x = 0 always gives 0 (False). The result is a
value the rest of the compiled program can branch on.
"""
import pennylane as qp
from catalyst import measure, qjit

NAME = "qs_mid_circuit"
PLACEMENT = {"device": "auto", "wires": 1}


def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(x):
        qp.RX(x, wires=0)
        return measure(wires=0)

    return circuit


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
