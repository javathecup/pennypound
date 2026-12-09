"""The [[13,1,3]] code now lives in app/codes.py (one copy); this shim keeps `from codes import ...` working for scripts in demos/."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.codes import AUX, Hx, Hz, LX, LZ, N, TAU  # noqa: E402,F401
