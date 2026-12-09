"""Write code.h (bit-packed Hx/Hz rows and logical masks) for the hgp13 code from demos/codes.py."""
import sys, pathlib
root = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / "demos"))
from codes import Hx, Hz, LX, LZ, N
rows = lambda H: ",".join(str(sum(1 << j for j in range(N) if H[i][j])) for i in range(len(H)))
lm = lambda L: sum(1 << q for q in L)
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "code.h")
out.write_text(f"#define NQ {N}\n#define NC {len(Hx)}\n"
               f"static const unsigned long long HX[]={{{rows(Hx)}}},HZ[]={{{rows(Hz)}}};\n"
               f"static const unsigned long long LXM={lm(LX)}ULL,LZM={lm(LZ)}ULL;\n")
