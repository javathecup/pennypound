"""Exact physics for the transverse-field Ising ring, without any quantum circuit: the references the
use-case circuits are checked against.

    H = -J sum_i Z_i Z_(i+1) - h sum_i X_i     (ring of n spins)

    quench(n, h, times)            <Z_0>, <Z_0 Z_1> of exp(-iHt)|00..0>      (scipy expm_multiply)
    trotter_quench(n, h, t, steps) the same, but with exactly the circuit's Trotter steps (numpy)
    ground_corr(n, h)              <Z_0 Z_(n/2)> in the true ground state  (scipy eigsh)
    adiabatic(n, h, steps, dt)     the circuit's ramp (field 1 -> h, coupling 0 -> 1), replayed in numpy
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import diags, csr_matrix
from scipy.sparse.linalg import eigsh, expm_multiply


def _zz_diag(n: int, a: int, b: int) -> np.ndarray:
    idx = np.arange(2**n)
    za = 1 - 2 * ((idx >> (n - 1 - a)) & 1)
    zb = 1 - 2 * ((idx >> (n - 1 - b)) & 1)
    return (za * zb).astype(float)


def _bond_sum(n: int) -> np.ndarray:
    return sum(_zz_diag(n, i, (i + 1) % n) for i in range(n))


def _x_sum(n: int) -> csr_matrix:
    dim = 2**n
    rows, cols = [], []
    idx = np.arange(dim)
    for i in range(n):
        rows.append(idx)
        cols.append(idx ^ (1 << (n - 1 - i)))
    return csr_matrix((np.ones(n * dim), (np.concatenate(rows), np.concatenate(cols))), shape=(dim, dim))


def hamiltonian(n: int, h: float, J: float = 1.0) -> csr_matrix:
    return csr_matrix(-J * diags(_bond_sum(n)) - h * _x_sum(n))


def _obs(psi: np.ndarray, n: int) -> tuple[float, float]:
    p = np.abs(psi) ** 2
    z0 = 1 - 2 * ((np.arange(2**n) >> (n - 1)) & 1)
    return float(p @ z0), float(p @ _zz_diag(n, 0, 1))


def quench(n: int, h: float, times: list[float], J: float = 1.0) -> list[tuple[float, float]]:
    psi0 = np.zeros(2**n, complex)
    psi0[0] = 1
    H = hamiltonian(n, h, J)
    out = []
    for t in times:
        out.append(_obs(expm_multiply(-1j * t * H, psi0), n))
    return out


def _rx_all(psi: np.ndarray, n: int, theta: float) -> np.ndarray:
    c, s = np.cos(theta / 2), -1j * np.sin(theta / 2)
    psi = psi.reshape([2] * n)
    for i in range(n):
        a = np.take(psi, 0, axis=i)
        b = np.take(psi, 1, axis=i)
        psi = np.stack([c * a + s * b, s * a + c * b], axis=i)
    return psi.reshape(-1)


def trotter_quench(n: int, h: float, t: float, steps: int, J: float = 1.0) -> tuple[float, float]:
    dt = t / steps
    psi = np.zeros(2**n, complex)
    psi[0] = 1
    phase = np.exp(1j * J * dt * _bond_sum(n))  # prod_i IsingZZ(-2 J dt) = exp(+i J dt sum ZZ)
    for _ in range(steps):
        psi = _rx_all(phase * psi, n, -2 * h * dt)
    return _obs(psi, n)


def ground_corr(n: int, h: float, J: float = 1.0) -> float:
    vals, vecs = eigsh(hamiltonian(n, h, J), k=1, which="SA")
    psi = vecs[:, 0]
    return float(np.abs(psi) ** 2 @ _zz_diag(n, 0, n // 2))


def adiabatic(n: int, h: float, steps: int, dt: float) -> float:
    psi = np.full(2**n, 2 ** (-n / 2), complex)
    bonds = _bond_sum(n)
    for k in range(steps):
        s = (k + 0.5) / steps
        field = (1 - s) + s * h
        psi = _rx_all(np.exp(1j * s * dt * bonds) * psi, n, -2 * field * dt)
    return float(np.abs(psi) ** 2 @ _zz_diag(n, 0, n // 2))
