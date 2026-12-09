"""qs_control_flow: Catalyst's compiled control flow: for_loop, while_loop, cond.

for_loop applies RY(x) n times on a chain of wires; while_loop keeps doubling an angle until it
passes a threshold (at most 20 times); cond picks a gate from a runtime boolean. All three stay loops and branches in
the compiled program instead of being unrolled in Python.
"""
import pennylane as qp
from catalyst import cond, for_loop, qjit, while_loop

NAME = "qs_control_flow"
PLACEMENT = {"device": "auto", "wires": 4}


def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(x, n, flip):
        @for_loop(0, n, 1)
        def chain(i):
            qp.RY(x, wires=i % 4)

        chain()

        # Bounded: stop when the angle passes 1.0 or after 20 doublings, so x <= 0 can't loop forever.
        @while_loop(lambda angle, k: (angle < 1.0) & (k < 20))
        def grow(angle, k):
            return angle * 2, k + 1

        angle, _ = grow(x, 0)
        qp.RX(angle, wires=3)

        @cond(flip)
        def maybe_flip():
            qp.PauliX(wires=0)

        maybe_flip()
        return qp.expval(qp.PauliZ(0)), qp.expval(qp.PauliZ(3))

    return circuit


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
