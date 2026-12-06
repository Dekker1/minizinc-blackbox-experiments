"""The pinned HiGHS (software/install/lib/libhighs) through its C API, with ctypes.

Two uses, both outside any CP solver:

- instances/published.py solves each instance's root LP for the duals of
  the root cut;
- tests and crosscheck.py solve the small instances as MIPs, as a reference
  optimum that shares no code with the models or the blackbox.

A problem is maximise or minimise c.x subject to rows a_i.x (<=, >= or =)
b_i and lb <= x <= ub, with the rows given densely (solve) or the columns
given sparsely (solve_columns). planning-scheduling/ uses solve_columns for
its root LPs and its time-indexed reference MIP.
"""

from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PREFIX = REPO / "software" / "install"

Int = ctypes.c_int32  # HighsInt, as HiGHS is built without HIGHSINT64
MODEL_STATUS = {7: "optimal", 8: "infeasible", 10: "unbounded", 13: "time_limit"}


@cache
def library() -> ctypes.CDLL:
    for name in ("libhighs.dylib", "libhighs.so"):
        path = PREFIX / "lib" / name
        if path.exists():
            lib = ctypes.CDLL(str(path))
            lib.Highs_create.restype = ctypes.c_void_p
            lib.Highs_destroy.argtypes = [ctypes.c_void_p]
            lib.Highs_run.argtypes = [ctypes.c_void_p]
            lib.Highs_getModelStatus.argtypes = [ctypes.c_void_p]
            lib.Highs_getObjectiveValue.argtypes = [ctypes.c_void_p]
            lib.Highs_getObjectiveValue.restype = ctypes.c_double
            for setter in ("Bool", "Int"):
                f = getattr(lib, f"Highs_set{setter}OptionValue")
                f.argtypes = [ctypes.c_void_p, ctypes.c_char_p, Int]
            lib.Highs_setDoubleOptionValue.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_double,
            ]
            lib.Highs_setStringOptionValue.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
            ]
            return lib
    raise FileNotFoundError(f"no libhighs in {PREFIX / 'lib'}: run software/install.sh highs")


@dataclass
class Result:
    status: str
    objective: float
    x: list[float]
    row_dual: list[float]


def solve(
    c: list[int],
    rows: list[list[int]],
    senses: str,
    rhs: list[int],
    lb: list[int],
    ub: list[int],
    *,
    maximise: bool = True,
    integer: bool = False,
    time_limit: float | None = None,
) -> Result:
    """Solve the LP (or, with integer, the MIP) single-threaded and quietly."""
    columns = [[(i, rows[i][j]) for i in range(len(rhs)) if rows[i][j]] for j in range(len(c))]
    return solve_columns(
        c, columns, senses, rhs, lb, ub, maximise=maximise, integer=integer, time_limit=time_limit
    )


def solve_columns(
    c: list[int],
    columns: list[list[tuple[int, int]]],
    senses: str,
    rhs: list[int],
    lb: list[int],
    ub: list[int],
    *,
    maximise: bool = True,
    integer: bool = False,
    time_limit: float | None = None,
) -> Result:
    """solve() with the matrix given sparsely, as (row, coefficient) pairs per column."""
    lib = library()
    n, m = len(c), len(rhs)
    starts, index, value = [0], [], []
    for col in columns:
        for i, a in col:
            index.append(i)
            value.append(float(a))
        starts.append(len(index))
    inf = math.inf
    row_lower = [-inf if s == "L" else float(b) for s, b in zip(senses, rhs, strict=True)]
    row_upper = [inf if s == "G" else float(b) for s, b in zip(senses, rhs, strict=True)]

    def doubles(v):
        return (ctypes.c_double * max(len(v), 1))(*v)

    def ints(v):
        return (Int * max(len(v), 1))(*v)

    h = lib.Highs_create()
    try:
        lib.Highs_setBoolOptionValue(h, b"output_flag", 0)
        lib.Highs_setIntOptionValue(h, b"threads", 1)
        lib.Highs_setIntOptionValue(h, b"random_seed", 0)
        if time_limit is not None:
            lib.Highs_setDoubleOptionValue(h, b"time_limit", float(time_limit))
        common = [
            ctypes.c_void_p(h), Int(n), Int(m), Int(len(index)), Int(1),
            Int(-1 if maximise else 1), ctypes.c_double(0.0),
            doubles(c), doubles(lb), doubles(ub), doubles(row_lower), doubles(row_upper),
            ints(starts), ints(index), doubles(value),
        ]  # fmt: skip
        if integer:
            rc = lib.Highs_passMip(*common, ints([1] * n))
        else:
            rc = lib.Highs_passLp(*common)
        if rc != 0:
            raise RuntimeError(f"HiGHS rejected the model (status {rc})")
        lib.Highs_run(h)
        status = MODEL_STATUS.get(lib.Highs_getModelStatus(h), "other")
        x, cd = (ctypes.c_double * n)(), (ctypes.c_double * n)()
        rv, rd = (ctypes.c_double * max(m, 1))(), (ctypes.c_double * max(m, 1))()
        lib.Highs_getSolution(ctypes.c_void_p(h), x, cd, rv, rd)
        return Result(status, lib.Highs_getObjectiveValue(h), list(x), list(rd)[:m])
    finally:
        lib.Highs_destroy(h)
