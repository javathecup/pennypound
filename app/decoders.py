"""Part 2 of 6: the decoders, the functions the coprocessor runs.

Upstream demo 2 builds its decoder in Python:

    from pennylane2.backline import css_bp_decoder
    hgp_bp_osd_decoder = css_bp_decoder(Hx, Hz, postprocess="osd", num_iters=10, platform="hip:gfx90a:64")

That compiles a GPU kernel with Triton for AMD (`hip:`) or NVIDIA (`cuda:`), neither of which
exists on a Mac. Here each decoder is a precompiled shared library exposing one C function with
the Backline b1 signature:

    size_t fn(const void *in, size_t in_len, void *out, size_t out_cap, void *ctx)

`in` is a 16-byte frame {u64 syndrome; u32 decoder_id; u32 seq}; the function writes the
correction into `out`. Same contract as upstream's precompiled Steane decoder (demos 1 and 3).

    hgp_decoder()      [[13,1,3]] lookup table, demos/hgp_decoder.c   (used with codes.py, demo 2)
    steane_decoder()   [[7,1,3]] Steane table shipped in the Catalyst wheel   (demo 1)
    echo_decoder()     returns its input unchanged: measures the transport alone
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pennylane as qp

from .obs import get

log = get("decoders")

ROOT = Path(__file__).resolve().parent.parent
SHLIB = ".dylib" if sys.platform == "darwin" else ".so"
# Where our own decoder libraries live (libhgp_decoder.dylib on macOS, .so on Linux).
# Default: demos/ in the repo, built by scripts/setup.sh. The container sets PP_DECODER_DIR.
DECODER_DIR = Path(os.environ.get("PP_DECODER_DIR", ROOT / "demos"))


@dataclass(frozen=True)
class Decoder:
    """One coprocessor function: which library, which exported symbol, and what it decodes."""

    name: str
    symbol: str
    lib: Path
    code: str
    about: str

    def available(self) -> bool:
        return self.lib.is_file()

    def coprocessor_fn(self) -> qp.CoprocessorFunction:
        """What qp.Coprocessor(coprocessor_fn=...) takes; the analogue of upstream's css_bp_decoder(...)."""
        if not self.available():
            log.error("decoder library missing", decoder=self.name, lib=str(self.lib),
                      hint="run scripts/setup.sh (Mac) or set PP_DECODER_DIR")
            raise RuntimeError(f"decoder {self.name!r}: library not found at {self.lib}")
        log.debug("coprocessor function", decoder=self.name, symbol=self.symbol, lib=str(self.lib),
                  bytes=self.lib.stat().st_size, code=self.code)
        return qp.CoprocessorFunction(self.symbol, lib_path=str(self.lib))


def _catalyst_lib(name: str) -> Path:
    """Upstream's precompiled decoders: $CATALYST_ROOT source build if set, else the wheel's copy."""
    if root := os.environ.get("CATALYST_ROOT"):
        return Path(root).expanduser() / "runtime" / "build" / "lib" / f"{name}{SHLIB}"
    import catalyst

    return Path(catalyst.__file__).parent / "lib" / f"{name}{SHLIB}"


def hgp_decoder() -> Decoder:
    return Decoder("hgp", "hgp_decoder", DECODER_DIR / f"libhgp_decoder{SHLIB}", "[[13,1,3]] HGP",
                   "lookup table; decoder_id 0: X syndrome -> Z correction, 1: Z syndrome -> X correction "
                   "(built by scripts/setup.sh from demos/hgp_decoder.c)")


def steane_decoder() -> Decoder:
    return Decoder("steane", "steane_coprocessor", _catalyst_lib("libsteane_coprocessor_cpu"), "[[7,1,3]] Steane",
                   "upstream's precompiled 8-entry table (optimal for Steane)")


def echo_decoder() -> Decoder:
    return Decoder("echo", "echo_coprocessor", _catalyst_lib("libecho_coprocessor_cpu"), "none",
                   "returns its input; for timing the transport")


DECODERS = {d.name: d for d in (hgp_decoder(), steane_decoder(), echo_decoder())}
log.debug("decoder registry", decoder_dir=str(DECODER_DIR),
          available=",".join(n for n, d in DECODERS.items() if d.available()) or "none",
          missing=",".join(n for n, d in DECODERS.items() if not d.available()) or "none")
