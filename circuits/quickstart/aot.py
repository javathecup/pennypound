"""qs_aot: ahead-of-time compilation, where type hints on the arguments make Catalyst compile at definition.

The first call doesn't compile: it was done when program() built the function. (Dry runs therefore
stop before building it: COMPILES_ON_BUILD below.)
"""
import pennylane as qp
from catalyst import qjit

NAME = "qs_aot"
PLACEMENT = {"device": "auto", "wires": 2}
COMPILES_ON_BUILD = True


def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(x: float, y: float):
        qp.RX(x, wires=0)
        qp.RY(y, wires=1)
        qp.CNOT(wires=[0, 1])
        return qp.expval(qp.PauliZ(0) @ qp.PauliZ(1))

    return circuit


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
