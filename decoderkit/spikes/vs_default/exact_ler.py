"""Exact logical error rates (code-capacity, i.i.d. bit flips) by enumerating every error pattern.

Compares, for each code, the decoder against the maximum-likelihood (ML) optimum:
  - Steane [[7,1,3]]: upstream's precompiled table (SteaneLut.hpp at Catalyst v0.16.0b1).
  - hgp13 [[13,1,3]]: our demos/libhgp_decoder.dylib (called through the b1 frame), the same
    table with its 15 unfilled syndromes filled by a min-weight choice, and ML.
Run: .venv/bin/python decoderkit/spikes/vs_default/exact_ler.py   (from the repo root)
"""
import ctypes, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "demos"))
from codes import Hz, LZ, N  # noqa: E402

PS = [1e-3, 1e-2, 5e-2, 1e-1]


def enum(n):
    return np.array([[(e >> q) & 1 for q in range(n)] for e in range(1 << n)], np.uint8)


def exact(H, L, table, sidx, errs, w, p):
    r = errs ^ table[sidx]
    fail = ((r @ H.T) % 2).any(1) | ((r @ L) % 2 == 1)
    return float((p**w * (1 - p) ** (len(L) - w))[fail].sum())


def ml(sidx, lpar, w, n, p, m):
    pr = p**w * (1 - p) ** (n - w)
    return sum(min(pr[(sidx == s) & (lpar == 0)].sum(), pr[(sidx == s) & (lpar == 1)].sum()) for s in range(1 << m))


# --- Steane, upstream default -------------------------------------------------------------
T = [-1, 6, 4, 5, 0, 3, 1, 2]  # SteaneLut: syndrome (check 0 = MSB) -> qubit
SH = np.array([[(mk >> (6 - q)) & 1 for q in range(7)] for mk in (0x78, 0x36, 0x1B)], np.uint8)
E7 = enum(7); w7 = E7.sum(1); s7 = ((E7 @ SH.T) % 2) @ np.array([4, 2, 1]); L7 = np.ones(7, np.uint8)
tab7 = np.zeros((8, 7), np.uint8)
for s, q in enumerate(T):
    if q >= 0:
        tab7[s, q] = 1
print("Steane [[7,1,3]]: upstream precompiled vs optimal (ML)")
for p in PS:
    d, o = exact(SH, L7, tab7, s7, E7, w7, p), ml(s7, (E7 @ L7) % 2, w7, 7, p, 3)
    print(f"  p={p:<6} default={d:.4e}  ML={o:.4e}  gap={(d - o) / o * 100:+.1f}%")

# --- hgp13, ours ---------------------------------------------------------------------------
lib = ctypes.CDLL(str(ROOT / "demos" / "libhgp_decoder.dylib"))
f = lib.hgp_decoder
f.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
f.restype = ctypes.c_size_t
H = np.array(Hz, np.uint8) % 2; m = H.shape[0]; L = np.zeros(N, np.uint8); L[list(LZ)] = 1
E = enum(N); w = E.sum(1); sidx = ((E @ H.T) % 2) @ (1 << np.arange(m)); lpar = (E @ L) % 2


def call(s):
    fr = (ctypes.c_uint8 * 16)()
    ctypes.memmove(fr, ctypes.byref(ctypes.c_uint64(s)), 8)
    ctypes.memmove(ctypes.addressof(fr) + 8, ctypes.byref(ctypes.c_uint32(1)), 4)
    o = ctypes.c_uint64(); f(fr, 16, ctypes.byref(o), 8, None)
    return np.array([(o.value >> q) & 1 for q in range(N)], np.uint8)


ours = np.array([call(s) for s in range(1 << m)])
unfilled = [s for s in range(1 << m) if ((H @ ours[s]) % 2 != [(s >> i) & 1 for i in range(m)]).any()]
filled = ours.copy()
for s in unfilled:
    k = np.where(sidx == s)[0]; filled[s] = E[k[w[k].argmin()]]
print(f"\nhgp13 [[13,1,3]] (Z checks): {len(unfilled)}/{1 << m} syndromes unfilled in our table (min weight 3; returns 0)")
for p in PS:
    a, b, o = exact(H, L, ours, sidx, E, w, p), exact(H, L, filled, sidx, E, w, p), ml(sidx, lpar, w, N, p, m)
    print(f"  p={p:<6} ours={a:.4e}  ours+fill={b:.4e}  ML={o:.4e}  ours gap={(a - o) / o * 100:+.1f}%")
