"""The collector on a hand-made run set: task mapping, outcomes, validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from common import collect

yaml = YAML(typ="safe")
yaml.default_flow_style = False

CONFIGS = ["plain", "bb"]
LIMIT = 10.0


def make_run_set(tmp_path: Path, runs: dict[tuple[int, str], dict]) -> Path:
    """runs maps (row, configuration) to stats, solutions and side-file fields."""
    run_dir = tmp_path / "run"
    (run_dir / "side").mkdir(parents=True)
    instances = run_dir / "instances-submitted.csv"
    instances.write_text(
        "problem,model,data_file\n" + "".join(f"p{r},/m.mzn,/d{r}.dzn\n" for r in (1, 2, 3))
    )
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "instances": str(instances),
                "configurations": CONFIGS,
                "solvers": {"plain": "org.gecode.gecode", "bb": "solutions.huub.blackbox-poc"},
                "timeout_s": LIMIT,
                "mem_cap_mb": None,
            }
        )
    )
    for (row, name), run in runs.items():
        stem = run_dir / f"{row}_{name}"
        if "stats" in run:
            with open(f"{stem}_stats.yml", "w") as fh:
                yaml.dump({"problem": f"p{row}", "configuration": name, **run["stats"]}, fh)
        with open(f"{stem}_sol.yml", "w") as fh:
            yaml.dump(
                [{"status": "SATISFIED", "solution": s} for s in run.get("solutions", [])], fh
            )
        if "side" in run:
            task = (row - 1) * len(CONFIGS) + CONFIGS.index(name) + 1
            side = {
                "task": str(task),
                "configuration": name,
                "started": 1.0,
                "peak_rss_bytes": 100 * 2**20,
                "memout": False,
                "returncode": 0,
                "stderr_tail": "",
                **run["side"],
            }
            (run_dir / "side" / f"{task}_1.json").write_text(json.dumps(side))
    return run_dir


def optimal(obj, time=1.0, **extra):
    return {
        "status": "OPTIMAL_SOLUTION",
        "objective": obj,
        "method": "minimize",
        "time": time,
        "nodes": 10,
        "failures": 4,
        **extra,
    }


def by_run(table):
    return {(r.row, r.configuration): r for r in table.itertuples()}


def test_outcomes_and_side_files(tmp_path):
    run_dir = make_run_set(
        tmp_path,
        {
            (1, "plain"): {
                "stats": optimal(5),
                "solutions": [{"x": 7}, {"x": 5}],
                "side": {"peak_rss_bytes": 50 * 2**20, "stderr_tail": "calls=12\n"},
            },
            (1, "bb"): {"stats": optimal(5, time=2.0), "solutions": [{"x": 5}], "side": {}},
            # Proved, but after the limit: compilation overran.
            (2, "plain"): {
                "stats": optimal(9, time=LIMIT + 4),
                "solutions": [{"x": 9}],
                "side": {},
            },
            (2, "bb"): {
                "stats": {
                    "status": "SATISFIED",
                    "objective": 11,
                    "method": "minimize",
                    "time": LIMIT + 0.2,
                },
                "solutions": [{"x": 11}],
                "side": {},
            },
            (3, "plain"): {
                "stats": {"status": "ERROR", "time": 3.0},
                "side": {"memout": True, "returncode": -9},
            },
            # (3, "bb") has no results at all.
        },
    )
    calls = {"calls": lambda tail: int(tail.split("=")[1]) if "calls=" in tail else None}
    table = collect.collect(run_dir, stderr_parser=lambda t: {k: f(t) for k, f in calls.items()})
    runs = by_run(table)

    assert runs[(1, "plain")].outcome == "solved"
    assert runs[(1, "plain")].peak_rss_mb == 50
    assert runs[(1, "plain")].calls == 12
    assert runs[(1, "plain")].effort == 10  # Gecode: nodes
    assert runs[(1, "bb")].effort == 4  # Huub: failures
    assert runs[(1, "plain")].task == 1 and runs[(1, "bb")].task == 2
    assert runs[(2, "plain")].outcome == "limit"
    assert not runs[(2, "plain")].solved_within_limit
    assert runs[(2, "bb")].outcome == "limit"
    assert runs[(3, "plain")].outcome == "memout"
    assert runs[(3, "bb")].outcome == "missing"
    assert not table["optimum_conflict"].any()


def test_a_task_killed_by_slurms_memory_limit_is_a_memout(tmp_path):
    """MiniZinc's compilation, outside the wrapper's cap, ran past the SLURM request."""
    run_dir = make_run_set(
        tmp_path,
        {
            (1, "plain"): {
                "stats": {
                    "status": "ERROR",
                    "time": 417.0,
                    "error": "MiniZinc stopped with a non-zero exit code",
                },
            },
            (1, "bb"): {"stats": {"status": "ERROR", "time": 3.0}},
        },
    )
    (run_dir / "task-logs").mkdir()
    (run_dir / "task-logs" / "1.log").write_text(
        "[2026-12-08T20:38:14.004] error: Detected 1 oom_kill event in StepId=1.batch.\n"
    )
    (run_dir / "task-logs" / "2.log").write_text("")
    runs = by_run(collect.collect(run_dir))
    assert runs[(1, "plain")].outcome == "memout" and runs[(1, "plain")].memout
    assert runs[(1, "bb")].outcome == "error"


def test_validator_marks_a_run_invalid(tmp_path):
    run_dir = make_run_set(
        tmp_path,
        {
            (1, "plain"): {"stats": optimal(5), "solutions": [{"x": 7}, {"x": 5}], "side": {}},
            (1, "bb"): {"stats": optimal(5), "solutions": [{"x": 6}, {"x": 5}], "side": {}},
        },
    )

    def odd_only(instance, solution):
        assert instance["problem"] == "p1"
        return None if solution["solution"]["x"] % 2 else "x is even"

    runs = by_run(collect.collect(run_dir, validator=odd_only))
    assert runs[(1, "plain")].valid is True
    assert runs[(1, "bb")].valid is False
    assert runs[(1, "bb")].outcome == "invalid"
    assert not runs[(1, "bb")].solved_within_limit
    assert runs[(1, "bb")].invalid_reason == "solution 1: x is even"


def test_command_validator(tmp_path):
    script = tmp_path / "check.py"
    script.write_text(
        "import json, sys\n"
        "d = json.load(sys.stdin)\n"
        "sys.exit(0 if d['solution']['solution']['x'] > 0 else 'x must be positive')\n"
    )
    validate = collect.command_validator([sys.executable, str(script)])
    assert validate({"problem": "p"}, {"solution": {"x": 1}}) is None
    assert validate({"problem": "p"}, {"solution": {"x": 0}}) == "x must be positive"


def test_conflicting_optima_are_flagged(tmp_path):
    run_dir = make_run_set(
        tmp_path,
        {
            (1, "plain"): {"stats": optimal(5), "solutions": [{"x": 5}], "side": {}},
            (1, "bb"): {"stats": optimal(6), "solutions": [{"x": 6}], "side": {}},
            (2, "plain"): {"stats": optimal(3), "solutions": [{"x": 3}], "side": {}},
        },
    )
    table = collect.collect(run_dir)
    assert table.loc[table["row"] == 1, "optimum_conflict"].all()
    assert not table.loc[table["row"] == 2, "optimum_conflict"].any()


def test_side_file_for_wrong_configuration_is_an_error(tmp_path):
    run_dir = make_run_set(
        tmp_path,
        {
            (1, "plain"): {"stats": optimal(5), "side": {"configuration": "bb"}},
        },
    )
    with pytest.raises(ValueError, match="run.json maps it to plain"):
        collect.collect(run_dir)


def test_trace_and_run_record_columns(tmp_path):
    run_dir = make_run_set(
        tmp_path,
        {
            (1, "plain"): {"stats": optimal(5), "solutions": [{"x": 7}, {"x": 5}], "side": {}},
            (1, "bb"): {"stats": optimal(5), "solutions": [{"x": 5}], "side": {}},
        },
    )
    record = json.loads((run_dir / "run.json").read_text())
    (run_dir / "run.json").write_text(json.dumps(record | {"run_set": "main"}))
    table = collect.collect(run_dir, keep_solutions=True)
    runs = by_run(table)
    assert [s for _, s in runs[(1, "plain")].trace] == [{"x": 7}, {"x": 5}]
    assert runs[(2, "bb")].trace == []
    assert set(table["limit_s"]) == {LIMIT} and set(table["run_set"]) == {"main"}
    assert "trace" not in collect.collect(run_dir)


def test_collect_tree_and_merge_imported(tmp_path):
    for name in ("a", "b"):
        make_run_set(tmp_path / name, {(1, "plain"): {"stats": optimal(5), "side": {}}})
    table = collect.collect_tree(tmp_path)
    assert len(table) == 2 * 3 * len(CONFIGS)
    assert collect.collect_tree(tmp_path / "none").empty

    new = table[table["configuration"] == "plain"].drop_duplicates("problem")
    old = table.drop_duplicates(["problem", "configuration"]).assign(source="study")
    merged = collect.merge_imported(new, old, ["problem", "configuration"])
    assert len(merged) == 3 * len(CONFIGS)
    assert set(merged[merged["configuration"] == "plain"]["source"].fillna("new")) == {"new"}
    assert set(merged[merged["configuration"] == "bb"]["source"]) == {"study"}
