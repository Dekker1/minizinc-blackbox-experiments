"""Load the pinned libhighs and solve a tiny LP through its C API.

    python3 software/probe/highs_lp.py <prefix>

Maximise x + y subject to x + 2y <= 4, 3x + y <= 6 and x, y >= 0. The
optimum is x = 1.6, y = 1.2 with value 2.8, and the row duals are 0.4 and
0.2. Exits with status 1 if the library is not version 1.16.0, does not
load, or gives another answer. Standard library only: check.sh runs it with
the system python3.
"""

import ctypes
import sys
from pathlib import Path

prefix = Path(sys.argv[1])
names = ["libhighs.dylib", "libhighs.so"]
found = [prefix / "lib" / n for n in names if (prefix / "lib" / n).exists()]
if not found:
    sys.exit(f"no libhighs in {prefix / 'lib'}")
lib = ctypes.CDLL(str(found[0]))
lib.Highs_version.restype = ctypes.c_char_p
version = lib.Highs_version().decode()
if version != "1.16.0":
    sys.exit(f"libhighs is version {version}, expected 1.16.0")

Int = ctypes.c_int32  # HighsInt without HIGHSINT64
D2, I = ctypes.c_double * 2, Int * 2
col_value, col_dual, row_value, row_dual = D2(), D2(), D2(), D2()
col_basis, row_basis, status = I(), I(), Int()
inf = float("inf")
rc = lib.Highs_lpCall(
    Int(2), Int(2), Int(4), Int(1), Int(-1), ctypes.c_double(0),  # colwise, maximise
    D2(1, 1), D2(0, 0), D2(inf, inf), D2(-inf, -inf), D2(4, 6),
    (Int * 3)(0, 2, 4), (Int * 4)(0, 1, 0, 1), (ctypes.c_double * 4)(1, 3, 2, 1),
    col_value, col_dual, row_value, row_dual, col_basis, row_basis, ctypes.byref(status),
)  # fmt: skip
got = [col_value[0], col_value[1], row_dual[0], row_dual[1]]
want = [1.6, 1.2, 0.4, 0.2]
if rc != 0 or status.value != 7 or any(abs(a - b) > 1e-9 for a, b in zip(got, want)):
    sys.exit(f"wrong answer: status {rc}/{status.value}, x, y, duals = {got}")
print(f"HiGHS {version}: x = {got[0]:g}, y = {got[1]:g}")
