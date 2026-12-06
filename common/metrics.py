"""The measures the analyses compare variants by, defined once.

- A run is solved when the collector's outcome is "solved": it proved its
  answer within the limit, compilation included, and every solution is valid.
- PAR2 is a run's time when it is solved and twice the limit otherwise.
- The best variant of a set is the one that solves the most runs, ties broken
  by the lower mean PAR2.
- A ratio between two runs floors both sides first, at 0.01 s for times and at
  1 for effort (nodes or failures), so a run that finishes at once or at the
  root still counts. Ratios are summarised by their geometric mean.

`geomean` refuses a value that is not positive rather than dropping it: a zero
that reaches it is a missing floor, and dropping it would bias the mean.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import numpy as np
import pandas as pd

TIME_FLOOR_S = 0.01
EFFORT_FLOOR = 1.0


def geomean(xs: Iterable[float]) -> float:
    """The geometric mean of the values that are not NaN; NaN when there are none."""
    values = [float(x) for x in xs if x is not None and not pd.isna(x)]
    if any(not (x > 0 and math.isfinite(x)) for x in values):
        bad = [x for x in values if not (x > 0 and math.isfinite(x))]
        raise ValueError(f"geomean of values that are not positive and finite: {bad[:5]}")
    return math.exp(sum(map(math.log, values)) / len(values)) if values else math.nan


def ratios(a: Iterable[float], b: Iterable[float], floor: float) -> list[float]:
    """a / b, pair by pair, with both sides floored first."""
    return [max(float(x), floor) / max(float(y), floor) for x, y in zip(a, b, strict=True)]


def time_ratio(a: Iterable[float], b: Iterable[float]) -> float:
    """The geometric mean of a / b over paired run times."""
    return geomean(ratios(a, b, TIME_FLOOR_S))


def effort_ratio(a: Iterable[float], b: Iterable[float]) -> float:
    """The geometric mean of a / b over paired effort counts."""
    return geomean(ratios(a, b, EFFORT_FLOOR))


def solved(outcome: pd.Series) -> pd.Series:
    return outcome == "solved"


def par2(time_s: pd.Series, is_solved: pd.Series, limit_s: pd.Series | float) -> pd.Series:
    """A solved run's time, and twice the limit for every other run."""
    return pd.Series(
        np.where(is_solved, time_s.astype(float), 2 * np.asarray(limit_s, dtype=float)),
        index=time_s.index,
    )


def score(runs: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Solved runs and mean PAR2 per variant, best first.

    `runs` needs the columns `solved` and `par2`; `by` names the columns that
    make a variant, such as ["model_key", "configuration"].
    """
    table = runs.groupby(by).agg(solved=("solved", "sum"), par2=("par2", "mean"))
    return table.sort_values(["solved", "par2"], ascending=[False, True], kind="stable")


def best_variant(runs: pd.DataFrame, by: list[str]):
    """The variant (a value of `by`, a tuple when `by` has several columns) that
    solves the most, ties broken by mean PAR2; None when `runs` is empty."""
    if runs.empty:
        return None
    return score(runs, by).index[0]
