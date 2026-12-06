"""Check that the pinned libhighs solves the MIPs that 1.16.0 presolved wrongly.

    python3 software/probe/highs_mip_presolve.py <prefix> <model.mps> <optimum> ...

Solves each MPS model as a MIP with presolve on, single-threaded and with
random seed 0, and requires the given optimum. HiGHS 1.16.0 declares both
models in software/highs-presolve-enumeration infeasible and 1.16.1 solves
them (see the README there). Exits with status 1 on a wrong answer. Standard library only:
check.sh runs it with the system python3.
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
Int = ctypes.c_int32  # HighsInt without HIGHSINT64
lib.Highs_create.restype = ctypes.c_void_p
for f in ("Highs_destroy", "Highs_run", "Highs_getModelStatus"):
    getattr(lib, f).argtypes = [ctypes.c_void_p]
lib.Highs_getObjectiveValue.argtypes = [ctypes.c_void_p]
lib.Highs_getObjectiveValue.restype = ctypes.c_double
lib.Highs_readModel.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
lib.Highs_setBoolOptionValue.argtypes = [ctypes.c_void_p, ctypes.c_char_p, Int]
lib.Highs_setIntOptionValue.argtypes = [ctypes.c_void_p, ctypes.c_char_p, Int]
lib.Highs_setStringOptionValue.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]

OPTIMAL = 7
STATUS = {7: "optimal", 8: "infeasible", 10: "unbounded", 13: "time limit"}
failed = []
args = sys.argv[2:]
for path, want in zip(args[0::2], args[1::2], strict=True):
    h = lib.Highs_create()
    try:
        lib.Highs_setBoolOptionValue(h, b"output_flag", 0)
        lib.Highs_setIntOptionValue(h, b"threads", 1)
        lib.Highs_setIntOptionValue(h, b"random_seed", 0)
        lib.Highs_setStringOptionValue(h, b"presolve", b"on")
        if lib.Highs_readModel(h, path.encode()) not in (0, 1):  # ok or warning
            sys.exit(f"cannot read {path}")
        lib.Highs_run(h)
        status, objective = lib.Highs_getModelStatus(h), lib.Highs_getObjectiveValue(h)
    finally:
        lib.Highs_destroy(h)
    if status != OPTIMAL:
        failed.append(f"{Path(path).name}: {STATUS.get(status, f'status {status}')}, want {want}")
    elif abs(objective - float(want)) > 1e-6:
        failed.append(f"{Path(path).name}: optimum {objective:g}, want {want}")
    else:
        print(f"{Path(path).name}: optimum {objective:g}")
if failed:
    sys.exit("wrong answer: " + "; ".join(failed))
