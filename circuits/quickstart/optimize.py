"""qs_optimize: a whole optimisation loop compiled into one program: Optax SGD + catalyst.grad + a JAX loop.

Minimises <Z> after RX(theta); the optimum is theta = pi (where <Z> = -1). Every step, including
the gradient and the update, runs inside the compiled code.
"""
import jax
import optax
import pennylane as qp
from catalyst import grad, qjit

NAME = "qs_optimize"
PLACEMENT = {"device": "auto", "wires": 1}


def program(dev, steps=100, learning_rate=0.4):
    @qp.qnode(dev, diff_method="adjoint")
    def cost(theta):
        qp.RX(theta, wires=0)
        return qp.expval(qp.PauliZ(0))

    opt = optax.sgd(learning_rate)

    @qjit
    def train(theta):
        def step(_, carry):
            theta, state = carry
            g = grad(cost)(theta)
            updates, state = opt.update(g, state)
            return optax.apply_updates(theta, updates), state

        theta, _ = jax.lax.fori_loop(0, steps, step, (theta, opt.init(theta)))
        return theta, cost(theta)

    return train


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
