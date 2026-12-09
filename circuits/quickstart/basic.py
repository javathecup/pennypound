"""qs_basic: the first quick-start example, a QNode compiled with qjit (JIT: compiles on the first call).

H on wire 0, RX(theta) on wire 1, CNOT(0, 1), <Z1>. <Z1> is 0 for every theta: the control is in
superposition, so wire 1 ends up an even mix whatever RX did.
"""
import pennylane as qp
from catalyst import qjit

NAME = "qs_basic"
PLACEMENT = {"device": "auto", "wires": 2}


def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(theta):
        qp.Hadamard(wires=0)
        qp.RX(theta, wires=1)
        qp.CNOT(wires=[0, 1])
        return qp.expval(qp.PauliZ(wires=1))

    return circuit


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
