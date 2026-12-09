"""ising_quench: a chain of N quantum spins, all pointing up, suddenly put in a sideways magnetic field h. How does the magnetisation evolve over time t?

Physics: transverse-field Ising ring, H = -J sum Z_i Z_(i+1) - h sum X_i (J = 1, periodic). The state
starts as |00...0> (all spins up, the ground state when h = 0) and evolves under exp(-iHt),
approximated by `steps` Trotter steps (each step: IsingZZ on every bond, then RX on every spin).
Returns <Z_0> (magnetisation of one spin) and <Z_0 Z_1> (nearest-neighbour correlation).

Size grows with n (option): the state has 2^n complex amplitudes, so every extra spin doubles the
memory and time of an exact simulation. inputs/usecase/ checks n = 4 .. 20 against exact time
evolution (scipy expm_multiply) within the Trotter error.

    pennypound circuits/usecase/ising_quench.py 1.0 1.5 30 -o n=8
"""
import pennylane as qp
from catalyst import for_loop, qjit

NAME = "ising_quench"
PLACEMENT = {"device": "auto"}


def wires(n=8):
    """One qubit per spin; lets device="auto" pick the measured best simulator for this size."""
    return n


def explain(h, t, steps, n=8):
    """The experiment's parameters in plain words (used by QUANTUM-REQUIRED.txt and the TUI)."""
    return [
        ("h", h, "strength of the sideways magnetic field (in units of the spin-spin coupling J = 1)"),
        ("t", t, "how long the spins evolve after the field is switched on"),
        ("steps", steps, "Trotter steps: time is chopped into this many small steps"),
        ("dt", round(t / steps, 6), "size of each time step = t / steps (smaller = more accurate, more gates)"),
        ("n", n, "number of spins in the ring = number of qubits"),
    ]


def resources(h, t, steps, n=8):
    """Gate counts per call, for the QUANTUM-REQUIRED forecast (app/limits.py). Each Trotter step: one
    IsingZZ per bond (a native two-qubit ZZ interaction; 2 CNOTs + 1 rotation if compiled to CNOTs) and
    one RX per spin. Depth per step: the ring's bonds in 2 non-overlapping layers (3 if n is odd) + 1 RX layer."""
    bond_layers = 2 if n % 2 == 0 else 3
    return {"gates": 2 * n * steps, "two_qubit_gates": n * steps, "depth": steps * (bond_layers + 1)}


def program(dev, n=8, J=1.0):
    @qjit
    @qp.qnode(dev)
    def evolve(h, t, steps):
        dt = t / steps

        @for_loop(0, steps, 1)
        def trotter_step(_):
            for i in range(n):  # exp(+i J dt Z_i Z_i+1) on every bond of the ring
                qp.IsingZZ(-2 * J * dt, wires=[i, (i + 1) % n])
            for i in range(n):  # exp(+i h dt X_i) on every spin
                qp.RX(-2 * h * dt, wires=i)

        trotter_step()
        return qp.expval(qp.PauliZ(0)), qp.expval(qp.PauliZ(0) @ qp.PauliZ(1))

    return evolve


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
