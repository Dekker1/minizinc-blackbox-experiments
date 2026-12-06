"""The shared comparison measures."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from common import metrics


def test_geomean():
    assert metrics.geomean([2, 8]) == pytest.approx(4)
    assert metrics.geomean([4, math.nan, None]) == pytest.approx(4)
    assert math.isnan(metrics.geomean([]))
    with pytest.raises(ValueError, match="not positive"):
        metrics.geomean([1, 0])
    with pytest.raises(ValueError, match="not positive"):
        metrics.geomean([1, math.inf])


def test_ratios_floor_both_sides():
    assert metrics.ratios([0, 10], [5, 0], 1) == [0.2, 10.0]
    assert metrics.time_ratio([0.001, 2], [0.002, 1]) == pytest.approx(math.sqrt(2))
    assert metrics.effort_ratio([0, 100], [0, 25]) == pytest.approx(2)


def test_par2_and_best_variant():
    runs = pd.DataFrame(
        {
            "model": ["a", "a", "b", "b", "c", "c"],
            "outcome": ["solved", "limit", "solved", "solved", "solved", "error"],
            "time_s": [1.0, 60.0, 30.0, 40.0, 0.5, 0.1],
            "limit_s": 60.0,
        }
    )
    runs["solved"] = metrics.solved(runs["outcome"])
    runs["par2"] = metrics.par2(runs["time_s"], runs["solved"], runs["limit_s"])
    assert list(runs["par2"]) == [1.0, 120.0, 30.0, 40.0, 0.5, 120.0]
    # b solves both; a and c one each, and c has the lower PAR2.
    assert list(metrics.score(runs, ["model"]).index) == ["b", "c", "a"]
    assert metrics.best_variant(runs, ["model"]) == "b"
    assert metrics.best_variant(runs.iloc[0:0], ["model"]) is None
    runs["config"] = "x"
    assert metrics.best_variant(runs, ["model", "config"]) == ("b", "x")
