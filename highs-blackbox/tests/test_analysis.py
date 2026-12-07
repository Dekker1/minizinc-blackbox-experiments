"""Tests of the HiGHS comparison on small hand-made tables."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import analysis
import extract

from common import metrics


def run(problem, model, kind, config="highs", status="OPTIMAL_SOLUTION", **kw):
    solved = status == "OPTIMAL_SOLUTION"
    return {
        "experiment": kw.get("experiment", "toy"),
        "problem": problem,
        "model_key": model,
        "kind": kind,
        "configuration": config,
        "run_set": kw.get("run_set", "highs"),
        "limit_s": 60,
        "method": "minimize",
        "status": status,
        "outcome": "solved" if solved else kw.get("outcome", "limit"),
        "objective": kw.get("objective", 10.0),
        "time_s": kw.get("time_s", 1.0 if solved else 60.0),
        "nodes": kw.get("nodes", 100),
        "peak_rss_mb": 50,
        "valid": kw.get("valid", True),
        "invalid_reason": None,
        "optimum_conflict": None,
    }


def table(rows) -> pd.DataFrame:
    t = pd.DataFrame(rows)
    t["solved"] = metrics.solved(t["outcome"])
    t["par2"] = metrics.par2(t["time_s"], t["solved"], t["limit_s"])
    t["best"] = analysis.best_found(t)
    return t


def toy() -> pd.DataFrame:
    """Two instances: the blackbox proves both, ten times faster; plain proves one."""
    return table(
        [
            run("a", "plain", "plain", time_s=10.0, nodes=1000),
            run("b", "plain", "plain", status="SATISFIED", objective=12.0),
            run("a", "bb", "bounds", time_s=1.0, nodes=100),
            run("b", "bb", "bounds", time_s=2.0, nodes=50),
            run("a", "bb", "bounds", config="highs-noreason", time_s=4.0, nodes=400),
            run("b", "bb", "bounds", config="highs-noreason", status="SATISFIED"),
        ]
    )


def test_best_found_follows_the_objective_sense():
    t = table(
        [
            run("a", "p", "plain", status="SATISFIED", objective=5.0),
            run("a", "b", "bounds", status="SATISFIED", objective=7.0),
        ]
    )
    assert list(t["best"]) == [True, False]
    t["method"] = "maximize"
    assert list(analysis.best_found(t)) == [False, True]


def test_best_found_ignores_invalid_runs():
    t = table(
        [
            run("a", "p", "plain", status="SATISFIED", objective=5.0, valid=False),
            run("a", "b", "bounds", status="SATISFIED", objective=7.0),
        ]
    )
    assert list(t["best"]) == [False, True]


def test_comparison_pairs_best_plain_with_best_blackbox():
    row = analysis.comparison(toy()).iloc[0]
    assert (row["best plain"], row["plain solved"]) == ("plain", 1)
    assert (row["best blackbox"], row["bb solved"]) == ("bb", 2)
    # On the one instance both prove, plain over blackbox.
    assert row["both"] == 1
    assert row["speed-up"] == "10.00"
    assert row["node ratio"] == "10.00"


def test_best_objective_breaks_a_tie_when_nothing_is_proved():
    t = table(
        [
            run("a", "p1", "plain", status="SATISFIED", objective=9.0),
            run("b", "p1", "plain", status="SATISFIED", objective=9.0),
            run("a", "p2", "plain", status="SATISFIED", objective=8.0),
            run("b", "p2", "plain", status="SATISFIED", objective=8.0),
        ]
    )
    best, runs = analysis.variant(t, ["p1", "p2"], ["highs"])
    assert best == ("p2", "highs") and len(runs) == 2


def test_ablation_flips_the_default():
    row = analysis.ablation(toy()).iloc[0]
    assert (row["model"], row["explained"]) == ("bb", "yes")
    assert (row["solved"], row["flipped solved"]) == (2, 1)
    assert row["time ratio"] == "4.00"


def test_checks_report_invalid_runs_and_conflicting_optima():
    t = toy()
    assert analysis.checks(t) == []
    bad = table([*toy().to_dict("records"), run("a", "x", "plain", objective=9.0)])
    assert any("different optima" in p for p in analysis.checks(bad))
    bad = table([run("a", "p", "plain", status="SATISFIED", outcome="invalid", valid=False)])
    assert len(analysis.checks(bad)) == 1
    memout = table([run("a", "p", "plain", status="UNKNOWN", outcome="memout")])
    assert analysis.checks(memout) == []


def test_summary_tex_has_one_row_per_run_set():
    t = toy()
    text = analysis.summary_tex(t)
    assert text.count(r"\\") == 3  # the two header rows and one experiment
    assert r"\texttt{plain} & 1 & 1 & \texttt{bb} & 2 & 2 & 1 & 10.00 & 10.00" in text
    two = table(
        [*t.to_dict("records"), *(dict(r, run_set="highs-big") for r in t.to_dict("records"))]
    )
    text = analysis.summary_tex(two)
    assert "toy (big)" in text


def test_kinds_reads_every_layout_of_highs_cells():
    flat = SimpleNamespace(HIGHS_CELLS={"highs": ["p", "b", "v"], "highs-noreason": ["b"],
                                        "highs-allreason": ["v"]})  # fmt: skip
    assert extract.kinds(flat) == {"p": "plain", "b": "bounds", "v": "value"}
    family = SimpleNamespace(HIGHS_CELLS={"f": {"highs": ["p", "b"], "highs-noreason": ["b"]}})
    assert extract.kinds(family) == {"p": "plain", "b": "bounds"}
    pairs = SimpleNamespace(HIGHS_CELLS={"highs": [("i", "p"), ("i", "b")],
                                         "highs-noreason": [("i", "b")]})  # fmt: skip
    assert extract.kinds(pairs) == {"p": "plain", "b": "bounds"}
    formulations = SimpleNamespace(HIGHS_FORMULATIONS={"highs": ["p"]})
    assert extract.kinds(formulations) == {"p": "plain"}
