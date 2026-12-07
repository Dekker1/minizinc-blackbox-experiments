"""The challenge harness: instance selection, solution encoding, verdicts, structure checks."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "challenge"))

import analysis
import bench
import inventory
import validate


def rows(sizes):
    return [{"key": f"k{i}", "plain_fzn_bytes": str(s)} for i, s in enumerate(sizes)]


def test_spread_keeps_small_groups():
    group = rows([5, 1])
    assert bench.spread(group, 3) == group


def test_spread_covers_the_size_range():
    group = rows([50, 10, 40, 20, 30])
    assert [r["plain_fzn_bytes"] for r in bench.spread(group, 3)] == ["10", "30", "50"]
    assert [r["plain_fzn_bytes"] for r in bench.spread(group, 1)] == ["30"]


def test_encode_solution_values():
    assert validate._encode(True) is True
    assert validate._encode(3) == 3
    assert validate._encode("Red") == {"e": "Red"}
    assert validate._encode({3: None, 1: None}) == {"set": [1, 3]}  # ruamel's !!set
    assert validate._encode(frozenset({2, 1})) == {"set": [1, 2]}
    assert validate._encode([["A", 1], [False]]) == [[{"e": "A"}, 1], [False]]


def test_same_objective():
    assert validate._same(10, 10)
    assert not validate._same(10, 11)
    assert validate._same(1.0, 1.0 + 1e-9)
    assert not validate._same(1.0, 1.001)


def run(**kw):
    """One run of a pair, as analysis.collect_setting builds it."""
    base = {
        "status": "SATISFIED",
        "objective": None,
        "outcome": "ok",
        "invalid_reason": None,
        "solutions": 0,
        "error": None,
        "stderr_tail": None,
        "lp_status_run": "added",
        "solved_within_limit": False,
        "time_s": 60.0,
    }
    return base | kw


def proved(objective, time_s):
    return run(
        status="OPTIMAL_SOLUTION",
        objective=objective,
        solutions=1,
        solved_within_limit=True,
        time_s=time_s,
    )


def unproved(objective):
    return run(objective=objective, solutions=0 if objective is None else 1)


@pytest.mark.parametrize(
    ("plain", "lp", "method", "expected"),
    [
        (proved(10, 2.0), proved(11, 2.0), "minimize", "issue"),  # optima differ
        (proved(10, 2.0), run(outcome="invalid", invalid_reason="x"), "minimize", "issue"),
        (proved(10, 2.0), proved(12, 2.0) | {"solutions": 1}, "maximize", "issue"),
        (unproved(10), unproved(12) | {"lp_status_run": "too-large"}, "minimize", "issue"),
        (run(status="UNSATISFIABLE"), unproved(5), "minimize", "issue"),  # plain is wrong
        (proved(10, 10.0), proved(10, 2.0), "minimize", "win"),
        (proved(10, 2.0), proved(10, 10.0), "minimize", "loss"),
        (proved(10, 0.1), proved(10, 0.9), "minimize", "tie"),  # both below the floor
        (proved(10, 2.0), proved(10, 2.5), "minimize", "tie"),
        (unproved(10), proved(10, 50.0), "minimize", "win"),
        (unproved(10), run(outcome="memout"), "minimize", "loss"),
        (unproved(10), unproved(8), "minimize", "win"),
        (unproved(10), unproved(8), "maximize", "loss"),
        (unproved(None), unproved(8), "minimize", "win"),
        (unproved(10), unproved(10), "minimize", "tie"),
        (run(), run(), "satisfy", "tie"),
    ],
)
def test_verdict(plain, lp, method, expected):
    assert analysis.verdict(plain, lp, method)[0] == expected


def test_problem_class():
    assert analysis.problem_class(2, 0, 3) == "gain"
    assert analysis.problem_class(1, 0, 3) == "neutral"  # wins in less than half the pairs
    assert analysis.problem_class(0, 2, 4) == "harm"
    assert analysis.problem_class(1, 1, 3) == "mixed"
    assert analysis.problem_class(0, 0, 3) == "neutral"


TEXT_FZN = """\
var 0..5: x;
var 0..5: y:: output_var;
var bool: b;
array [1..2] of var int: xs = [x,y];
array [1..2] of int: c = [1,2];
constraint int_lin_le(c,xs,7);
constraint int_lin_le(c,[y,x],8);
constraint bool2int(b,x);
solve :: int_search(xs,input_order,indomain_min,complete) maximize X_INTRODUCED_3_;
"""


def test_text_signature(tmp_path):
    path = tmp_path / "m.fzn"
    path.write_text(TEXT_FZN)
    sig = inventory.fzn_signature(path)
    assert sig["var"] == 3
    assert sig["var array"] == 1
    assert sig["constraint int_lin_le"] == 2
    assert sig["constraint bool2int"] == 1
    assert sum(1 for k in sig if k.startswith("solve")) == 1
    assert not any("X_INTRODUCED" in k for k in sig)


def test_json_signature(tmp_path):
    fzn = {
        "variables": {"x": {"type": "int"}, "y": {"type": "int"}, "b": {"type": "bool"}},
        "arrays": {"xs": {"a": ["x", "y"]}, "c": {"a": [1, 2]}},
        "constraints": [
            {"id": "int_lin_le", "args": ["c", "xs", 7]},
            {"id": "int_lin_le", "args": ["c", ["y", "x"], 8]},
            {"id": "bool2int", "args": ["b", "x"]},
        ],
        "solve": {"method": "maximize", "objective": "X_INTRODUCED_3_"},
    }
    path = tmp_path / "m.json"
    path.write_text(json.dumps(fzn))
    sig = inventory.fzn_signature(path)
    assert sig["var"] == 3
    assert sig["var array"] == 1
    assert sig["constraint int_lin_le"] == 2


def test_structure_diff_explains_the_propagator():
    plain = Counter({"var": 10, "var array": 2, "constraint int_lin_le": 4})
    lp = plain + Counter(
        {
            "constraint gecode_blackbox_bounds": 1,
            "var array": 1,
            "constraint bool2int": 3,
            "var": 3,
        }
    )
    assert inventory.structure_diff(plain, lp) == {}


def test_structure_diff_reports_other_changes():
    plain = Counter({"var": 10, "constraint int_lin_le": 4})
    # A definition that the links kept: the variable and its constraint
    lp = plain + Counter(
        {"constraint gecode_blackbox_bounds": 1, "var": 1, "constraint int_lin_eq": 1}
    )
    assert inventory.structure_diff(plain, lp) == {"var": [10, 11], "constraint int_lin_eq": [0, 1]}
    # A bool2int whose integer variable was already there is not a link view
    lp = plain + Counter({"constraint gecode_blackbox_bounds": 1, "constraint bool2int": 1})
    assert inventory.structure_diff(plain, lp) == {"constraint bool2int": [0, 1]}


def test_classify():
    ok = {"ok": True, "stats": {"lpRelaxStatus": "added"}}
    assert inventory.classify({"plain": {"ok": False}}) == "plain-fails"
    assert inventory.classify({"plain": ok, "lp": {"ok": False}}) == "lp-breaks"
    assert inventory.classify({"plain": ok, "lp": ok}) == "added"
    empty = {"ok": True, "stats": {"lpRelaxStatus": "empty"}}
    assert inventory.classify({"plain": ok, "lp": empty}) == "no-lp"


def inventory_rows(year, problem, n):
    return [
        {
            "key": f"{year}/{problem}/i{i}",
            "year": year,
            "problem": problem,
            "solver": "gecode",
            "class": "added",
            "method": "minimize",
            "lp_status": "added",
            "lp_columns": 10,
            "lp_links": 5,
            "lp_side_s": 0.1,
            "lp_wall_s": 0.5,
            "structure_changed": False,
            "structure_diff": "{}",
        }
        for i in range(n)
    ]


def test_problem_repeated_from_an_earlier_year():
    import pandas as pd

    inv = pd.DataFrame(inventory_rows(2012, "p", 2) + inventory_rows(2015, "p", 2))
    repeated = {"2015/p/i0": "2012/p/i0", "2015/p/i1": "2012/p/i1"}
    settings, limits = {"gecode/lp": "gecode"}, {"gecode/lp": 60}
    t = analysis.problems_table(pd.DataFrame(), inv, settings, limits, repeated)
    cls = dict(zip(t["year"], t["class"]))
    assert cls == {2012: "not run", 2015: "repeat"}
    # A problem with an instance of its own is not a repeat
    t = analysis.problems_table(pd.DataFrame(), inv, settings, limits, {"2015/p/i0": "2012/p/i0"})
    assert dict(zip(t["year"], t["class"]))[2015] == "not run"
