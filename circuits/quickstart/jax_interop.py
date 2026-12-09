"""qs_jax_interop: a qjit circuit used inside plain JAX: jax.jit around it, jax.grad and jax.vmap through it.

Returns the cost, its gradient, and the cost for a batch of two parameter sets.
"""
import jax
import jax.numpy as jnp
import pennylane as qp
from catalyst import qjit

NAME = "qs_jax_interop"
PLACEMENT = {"device": "auto", "wires": 2}


def program(dev):
    @qjit
    @qp.qnode(dev)
    def circuit(params):
        qp.RX(params[0], wires=0)
        qp.RY(params[1], wires=1)
        qp.CNOT(wires=[0, 1])
        qp.RX(params[2], wires=1)
        return qp.probs(wires=[0, 1])

    @jax.jit
    def cost(params):
        return jnp.sum(jnp.cos(circuit(params)) ** 2)

    def workflow(a, b):
        p = jnp.array(a)
        return cost(p), jax.grad(cost)(p), jax.vmap(cost)(jnp.array([a, b]))

    return workflow


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
