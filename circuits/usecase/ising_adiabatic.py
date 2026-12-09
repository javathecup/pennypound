"""ising_adiabatic: prepare the ground state of a quantum magnet by slowly switching on the spin-spin coupling, then ask: is it magnetically ordered?

Physics: start in the ground state of a strong sideways field (every spin |+>), then over `steps`
Trotter steps of size dt (total time steps * dt) switch the coupling on, J(s) = s, while lowering
the field from 1 to the target, h(s) = (1 - s) + s h. If the ramp is slow enough, the state follows
the ground state all the way to
H = -sum Z_i Z_(i+1) - h sum X_i (the adiabatic theorem). Returns <Z_0 Z_(n/2)>: the correlation
between opposite sides of the ring, which stays large when the magnet is ordered (h < 1) and falls
towards 0 when the field melts the order (h > 1): the quantum phase transition. To end in the ordered
phase the ramp has to cross the transition, where the energy gap shrinks as the ring grows, so
bigger rings need slower ramps (measured: 80 steps suffice at n = 8, n = 12 needs 160).

    pennypound circuits/usecase/ising_adiabatic.py 0.5 160 0.25 -o n=8
"""
import pennylane as qp
from catalyst import for_loop, qjit

NAME = "ising_adiabatic"
PLACEMENT = {"device": "auto"}


def wires(n=8):
    """One qubit per spin; lets device="auto" pick the measured best simulator for this size."""
    return n


def explain(h, steps, dt, n=8):
    """The experiment's parameters in plain words (used by QUANTUM-REQUIRED.txt and the TUI)."""
    return [
        ("h", h, "target strength of the sideways field at the end of the ramp (coupling J = 1)"),
        ("steps", steps, "ramp steps: how gradually the coupling is switched on"),
        ("dt", dt, "time per ramp step"),
        ("ramp time", round(steps * dt, 6), "total preparation time = steps x dt (longer = closer to the true ground state)"),
        ("n", n, "number of spins in the ring = number of qubits"),
    ]


def resources(h, steps, dt, n=8):
    """Gate counts per call for the QUANTUM-REQUIRED forecast: a Hadamard layer, then per ramp step one
    IsingZZ per bond and one RX per spin (depth: 2-3 bond layers + 1 RX layer per step)."""
    bond_layers = 2 if n % 2 == 0 else 3
    return {"gates": n + 2 * n * steps, "two_qubit_gates": n * steps, "depth": 1 + steps * (bond_layers + 1)}


def program(dev, n=8):
    @qjit
    @qp.qnode(dev)
    def prepare(h, steps, dt):
        for i in range(n):
            qp.Hadamard(wires=i)  # |+>: ground state of -h sum X

        @for_loop(0, steps, 1)
        def ramp(k):
            s = (k + 0.5) / steps  # 0 -> 1 over the ramp
            field = (1 - s) + s * h  # strong field 1 -> target h
            for i in range(n):
                qp.IsingZZ(-2 * s * dt, wires=[i, (i + 1) % n])  # coupling 0 -> 1
            for i in range(n):
                qp.RX(-2 * field * dt, wires=i)

        ramp()
        return qp.expval(qp.PauliZ(0) @ qp.PauliZ(n // 2))

    return prepare


if __name__ == "__main__":
    from app.cli import run_file

    run_file(__file__)
