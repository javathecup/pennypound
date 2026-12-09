"""qs_gradients: catalyst.grad and catalyst.jacobian on a hybrid workflow, compiled end to end.

Returns d<Z>/dx for RX(x) (= -sin x) with the given QNode diff_method, plus the jacobian of the
two-outcome probabilities. method "auto" uses the QNode's diff_method; "fd" is finite differences.
"""
import pennylane as qp
from catalyst import grad, jacobian, qjit

NAME = "qs_gradients"
PLACEMENT = {"device": "auto", "wires": 1}


def program(dev, diff_method="adjoint", method="auto"):
    @qp.qnode(dev, diff_method=diff_method)
    def expval_z(x):
        qp.RX(x, wires=0)
        return qp.expval(qp.PauliZ(0))

    @qp.qnode(dev, diff_method="parameter-shift")
    def probs(x):
        qp.RX(x, wires=0)
        return qp.probs(wires=0)

    @qjit
    def workflow(x):
        return grad(expval_z, method=method)(x), jacobian(probs, method=method)(x)

    return workflow


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
