"""Upstream demo 2's algorithm (BP-OSD, 10 iterations) on hgp13, using the reference `ldpc` package on the CPU.

Upstream builds it with pennylane.backline.css_bp_decoder for Triton (hip/cuda), which can't run on this Mac.
Needs a separate env:  uv venv ldpcenv && uv pip install --python ldpcenv/bin/python ldpc numpy
Run:  ldpcenv/bin/python decoderkit/spikes/vs_default/bposd_ref.py   (from the repo root)
"""
import sys, time
from pathlib import Path
import numpy as np
from ldpc import BpOsdDecoder

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "demos"))
from codes import Hz, LZ, N  # noqa: E402

H = np.array(Hz, np.uint8) % 2; m = H.shape[0]; L = np.zeros(N, np.uint8); L[list(LZ)] = 1
E = np.array([[(e >> q) & 1 for q in range(N)] for e in range(1 << N)], np.uint8)
sidx = ((E @ H.T) % 2) @ (1 << np.arange(m)); w = E.sum(1); lpar = (E @ L) % 2
syn = [np.array([(s >> i) & 1 for i in range(m)], np.uint8) for s in range(1 << m)]
for p in [1e-3, 1e-2, 5e-2, 1e-1]:
    d = BpOsdDecoder(H, error_rate=p, max_iter=10, bp_method="product_sum", osd_method="osd_cs", osd_order=0)
    tab = np.array([d.decode(x) for x in syn], np.uint8)
    r = E ^ tab[sidx]; fail = ((r @ H.T) % 2).any(1) | ((r @ L) % 2 == 1)
    pr = p**w * (1 - p) ** (N - w); a = float(pr[fail].sum())
    o = sum(min(pr[(sidx == s) & (lpar == 0)].sum(), pr[(sidx == s) & (lpar == 1)].sum()) for s in range(1 << m))
    print(f"p={p:<6} bp-osd={a:.4e}  ML={o:.4e}  gap={(a - o) / o * 100:+.1f}%")
d = BpOsdDecoder(H, error_rate=0.01, max_iter=10, bp_method="product_sum", osd_method="osd_cs", osd_order=0)
for x in syn: d.decode(x)
t = time.perf_counter()
for k in range(20000): d.decode(syn[k & 63])
print(f"per call: {(time.perf_counter() - t) / 20000 * 1e6:.2f} us (includes Python call overhead)")
