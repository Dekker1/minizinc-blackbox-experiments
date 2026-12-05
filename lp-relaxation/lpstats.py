"""The call counters of the blackbox library (blackboxes/lp_bb.cpp).

With LP_BB_STATS set, the library writes one line to stderr at exit. ENV is
what a bench.py gives `common.solvers.wrapped_solver` so that the generated
shim sets it, and `parse_stats` is the collector's stderr parser for the line.
planning-scheduling uses the same library and loads this module by path.
"""

from __future__ import annotations

import re

ENV = {"LP_BB_STATS": "1"}

# The line lp_bb.cpp writes at exit with LP_BB_STATS set.
STATS_LINE = re.compile(r"^lp_bb calls=.*$", re.MULTILINE)
STATS_FIELD = re.compile(r"(\w+)=([0-9.]+)")


def parse_stats(stderr: str | None) -> dict:
    """The blackbox's counters from a run's stderr, as lp_* columns (empty without them)."""
    lines = STATS_LINE.findall(stderr or "")
    if not lines:
        return {}
    out = {}
    for k, v in STATS_FIELD.findall(lines[-1]):
        out[k if k.startswith("lp_") else f"lp_{k}"] = float(v) if "." in v else int(v)
    return out
