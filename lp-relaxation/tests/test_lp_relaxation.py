"""Tests of the LP-relaxation experiment: the blackbox, the data, the validator, the harness.

The blackbox tests build blackboxes/ with LPBB_TESTS against the pinned
HiGHS in software/install (run `software/install.sh highs` first):

- test_lp checks soundness, strength and purity on random small integer
  programs against brute force, in every option set;
- two mutants (dual signs flipped, fixing range one too large) must be
  caught as unsound by the same test.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import analysis
import bench
import crosscheck
import lpsolve
import lpstats
import pandas as pd
import published
import pytest
import validate

HERE = Path(__file__).resolve().parent.parent
PREFIX = HERE.parent / "software" / "install"
SMALL = HERE / "instances" / "small"


# --- The blackbox ------------------------------------------------------------------


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    if shutil.which("cmake") is None:
        pytest.skip("no cmake")
    if not (PREFIX / "lib" / "cmake" / "highs").exists():
        pytest.skip("no HiGHS in software/install: run software/install.sh highs")
    build = tmp_path_factory.mktemp("lpbb")
    subprocess.run(
        [
            "cmake",
            "-S",
            str(HERE / "blackboxes"),
            "-B",
            str(build),
            "-DCMAKE_BUILD_TYPE=Release",
            "-DLPBB_TESTS=ON",
            f"-DCMAKE_PREFIX_PATH={PREFIX}",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["cmake", "--build", str(build), "-j", str(os.cpu_count() or 2)],
        check=True,
        capture_output=True,
    )
    return build


def run_test(built: Path, program: str, trials: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(built / program), str(trials)],
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
    )


def test_blackbox_is_sound_strong_and_pure(built):
    r = run_test(built, "test_lp", 3000)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "errors=0" in r.stdout
    assert "weak_bounds=0" in r.stdout


@pytest.mark.parametrize("mutant", ["mutant_flip_sign", "mutant_off_by_one"])
def test_unsound_mutants_are_caught(built, mutant):
    r = run_test(built, mutant, 3000)
    assert r.returncode != 0
    assert "UNSOUND" in r.stdout


# --- Data ----------------------------------------------------------------------------


def small_names() -> list[str]:
    return sorted(p.stem for p in SMALL.glob("*.dzn"))


def test_small_instances_are_the_documented_ones():
    assert small_names() == sorted(published.SMALL_NAMES)


@pytest.mark.skipif(
    not (published.RAW / "mknap2.txt").exists(),
    reason="no OR-Library downloads: run instances/published.py prepare",
)
def test_small_instances_match_the_conversion():
    published.small(check=True)


@pytest.mark.parametrize("name", small_names())
def test_published_optimum_is_the_mip_optimum(name):
    inst = validate.load_instance(SMALL / f"{name}.dzn")
    assert inst.known_optimum
    assert crosscheck.mip_optimum(inst) == inst.known_optimum


def test_lpsolve_solves_a_tiny_lp():
    r = lpsolve.solve([1, 1], [[1, 2], [3, 1]], "LL", [4, 6], [0, 0], [10, 10])
    assert r.status == "optimal"
    assert r.objective == pytest.approx(2.8)
    assert r.row_dual == pytest.approx([0.4, 0.2])


@pytest.mark.parametrize("name", small_names())
def test_root_cut_holds_at_the_optimum(name):
    """The committed root duals give a cut every optimal solution satisfies."""
    inst = validate.load_instance(SMALL / f"{name}.dzn")
    d = inst.data
    if inst.problem == "mkp":
        x = mip_solution(inst)
        z = sum(p * t for p, t in zip(d["profit"], x, strict=True))
        reduced = [
            d["root_dual_scale"] * d["profit"][j]
            - sum(d["root_dual"][k] * d["weight"][k][j] for k in range(d["n_dims"]))
            for j in range(d["n_items"])
        ]
        rhs = sum(y * b for y, b in zip(d["root_dual"], d["capacity"], strict=True))
        lhs = d["root_dual_scale"] * z - sum(r * t for r, t in zip(reduced, x, strict=True))
        assert lhs <= rhs
    else:
        sign = 1 if inst.maximise else -1
        m, n = d["n_agents"], d["n_jobs"]
        x = mip_solution(inst)
        z = sign * sum(d["value"][k // n][k % n] * x[k] for k in range(m * n))
        reduced = [
            d["root_dual_scale"] * sign * d["value"][k // n][k % n]
            - d["root_dual_job"][k % n]
            - d["root_dual_agent"][k // n] * d["resource"][k // n][k % n]
            for k in range(m * n)
        ]
        rhs = sum(d["root_dual_job"]) + sum(
            y * c for y, c in zip(d["root_dual_agent"], d["capacity"], strict=True)
        )
        lhs = d["root_dual_scale"] * z - sum(r * t for r, t in zip(reduced, x, strict=True))
        assert lhs <= rhs


def mip_solution(inst: validate.Instance) -> list[int]:
    d = inst.data
    if inst.problem == "mkp":
        n = d["n_items"]
        r = lpsolve.solve(
            d["profit"], d["weight"], "L" * d["n_dims"], d["capacity"], [0] * n, [1] * n,
            integer=True,
        )  # fmt: skip
    else:
        m, n = d["n_agents"], d["n_jobs"]
        rows = [[1 if k % n == j else 0 for k in range(m * n)] for j in range(n)]
        rows += [[d["resource"][i][k % n] if k // n == i else 0 for k in range(m * n)]
                 for i in range(m)]  # fmt: skip
        r = lpsolve.solve(
            [d["value"][k // n][k % n] for k in range(m * n)], rows, "E" * n + "L" * m,
            [1] * n + d["capacity"], [0] * (m * n), [1] * (m * n),
            maximise=inst.maximise, integer=True,
        )  # fmt: skip
    return [round(v) for v in r.x]


# --- The validator ---------------------------------------------------------------------


def as_solution(inst: validate.Instance, x: list[int]) -> dict:
    d = inst.data
    if inst.problem == "mkp":
        return {"take": x, "objective": sum(p * t for p, t in zip(d["profit"], x, strict=True))}
    m, n = d["n_agents"], d["n_jobs"]
    agent = [next(i + 1 for i in range(m) if x[i * n + j]) for j in range(n)]
    return {"agent": agent, "objective": sum(d["value"][a - 1][j] for j, a in enumerate(agent))}


@pytest.mark.parametrize("name", ["weing1", "mknap1-03", "gap1-1", "gap5-2"])
def test_validator_accepts_the_optimum(name):
    inst = validate.load_instance(SMALL / f"{name}.dzn")
    assert validate.check(inst, as_solution(inst, mip_solution(inst))) is None


def test_validator_rejects_wrong_solutions():
    inst = validate.load_instance(SMALL / "weing1.dzn")
    good = as_solution(inst, mip_solution(inst))
    assert "worth" in validate.check(inst, good | {"objective": good["objective"] - 1})
    assert "over capacity" in validate.check(inst, {"take": [1] * 28, "objective": 0})
    assert "0..1" in validate.check(inst, {"take": [2] + [0] * 27, "objective": 0})
    better = validate.Instance(inst.problem, inst.data, True, good["objective"] - 1, 0)
    assert "proved optimum" in validate.check(better, good)

    gap = validate.load_instance(SMALL / "gap1-1.dzn")
    assert "over capacity" in validate.check(gap, {"agent": [1] * 15, "objective": 0})
    assert "out of" in validate.check(gap, {"agent": [0] * 15, "objective": 0})


def test_validator_picks_the_instance_among_the_data_files():
    data = bench.data_files(SMALL / "weing1.dzn", "lp-cold")
    assert validate.instance_file(data) == SMALL / "weing1.dzn"


def test_parse_dzn():
    d = validate.parse_dzn('n = 2; % c\ns = "max";\na = array2d(1..n, 1..3, [1, 2, 3,\n4, 5, 6]);')
    assert d == {"n": 2, "s": "max", "a": [[1, 2, 3], [4, 5, 6]]}


# --- The harness -----------------------------------------------------------------------


def test_every_model_key_round_trips():
    for p in [{"problem": "mkp"}, {"problem": "gap", "maximise": False}]:
        for key in bench.MODELS:
            models = bench.model_files(p, key)
            data = bench.data_files(SMALL / "x.dzn", key)
            assert bench.model_key(models, data) == key
            assert ("-lp.mzn" in models) == bench.MODELS[key].lp


def test_model_files_exist():
    for p in [{"problem": "mkp"}, {"problem": "gap", "maximise": True}]:
        for key in bench.MODELS:
            for f in bench.model_files(p, key).split(":"):
                assert Path(f).exists(), f
    for key in bench.MODELS:
        for f in bench.data_files(SMALL / "weing1.dzn", key).split(":"):
            assert Path(f).exists(), f


def test_parse_stats():
    line = (
        "x\nlp_bb calls=12 lp_solves=10 iterations=40 failures=2 farkas=1 tightened=3 "
        "fixings=7 skips=0 lp_s=0.0012 call_s=0.0020\n"
    )
    s = lpstats.parse_stats(line)
    assert s["lp_calls"] == 12 and s["lp_iterations"] == 40 and s["lp_fixings"] == 7
    assert s["lp_s"] == pytest.approx(0.0012) and s["lp_call_s"] == pytest.approx(0.002)
    assert lpstats.parse_stats("no counters") == {}


def test_the_shim_sets_the_counter_switch(tmp_path):
    if not shutil.which("sh") or not PREFIX.exists():
        pytest.skip("no software/install")
    for name in bench.SETTINGS:
        bench.configuration(name, tmp_path)
        shim = (tmp_path / "solvers" / f"{name}.sh").read_text()
        assert shim.count("LP_BB_STATS=1") == 1
        assert "BB_SIDE_DIR=" in shim


def test_columns_and_the_grid_cap():
    assert bench.columns({"problem": "mkp", "profit": [1] * 500}) == 500
    gap = {"problem": "gap", "capacity": [1] * 10, "value": [[1] * 200] * 10}
    assert bench.columns(gap) == 2000 > bench.MAX_COLUMNS


SMALL_GRID = [
    {"name": "weing1", "set": "mknap2", "problem": "mkp"},
    {"name": "gap1-1", "set": "gap1", "problem": "gap", "maximise": True},
]


def test_final_instances_keep_each_sets_range():
    def names(s: str, ids) -> list[dict]:
        return [{"set": s, "name": f"{s}-{i}"} for i in ids]

    grid = [
        *names("mknap1", ["01", "07"]),
        *[{"set": "mknap2", "name": n} for n in ["weing1", "weing2", "weing8", "weish15", "hp2"]],
        *names("cb4", [f"{i:02}" for i in range(1, 31)]),
        *names("gap12", range(1, 6)),
        *names("gapd", range(1, 4)),
    ]
    kept = [q["name"] for q in grid if bench.in_final(q)]
    assert kept == [
        "mknap1-01", "mknap1-07", "weing1", "weing8", "hp2", "cb4-01", "cb4-11", "cb4-21",
        "gap12-1", "gapd-1", "gapd-2", "gapd-3",
    ]  # fmt: skip


def test_final_models_are_locked_per_configuration_and_problem():
    assert set(bench.FINAL_MODELS) == set(bench.prelim_cells("main"))
    for config, by_problem in bench.FINAL_MODELS.items():
        assert set(by_problem) == {"mkp", "gap"}, config
        for plain, lp in by_problem.values():
            assert plain in bench.MODELS and lp in bench.MODELS
            assert plain in analysis.PLAIN and not bench.MODELS[plain].lp
            assert lp in analysis.LP and bench.MODELS[lp].lp


def test_final_grid_runs_exactly_the_locked_keys():
    grid = bench.final_grid(SMALL_GRID)
    assert list(grid) == ["main"]
    assert set(grid["main"]) == set(bench.prelim_cells("main"))
    for config, rows in grid["main"].items():
        for q in SMALL_GRID:
            keys = [k for p, k in rows if p is q]
            assert keys == list(bench.FINAL_MODELS[config][q["problem"]])


def final_calls(monkeypatch, *args) -> list[dict]:
    """bench.main on the final grid of SMALL_GRID, with each run call recorded."""
    calls = []

    def record(todo, out_dir, **kw):
        calls.append(kw | {"todo": todo, "out_dir": out_dir})

    monkeypatch.setattr(bench, "grid_instances", lambda sets=None: (SMALL_GRID, []))
    monkeypatch.setattr(bench, "run", record)
    monkeypatch.setattr("sys.argv", ["bench.py", "final", "--name", "zz-test", *args])
    bench.main()
    return calls


def test_final_grid_runs_at_300_s_into_the_main_run_set(monkeypatch):
    calls = final_calls(monkeypatch)
    assert bench.FINAL_TIMEOUT_S == 300
    assert [c["timeout_s"] for c in calls] == [300]
    assert calls[0]["out_dir"] == bench.RESULTS / "zz-test" / "main"
    assert calls[0]["run_set"] == "main"
    assert calls[0]["todo"] == bench.final_grid(SMALL_GRID)["main"]
    sliced = final_calls(monkeypatch, "--settings", "gecode")
    assert list(sliced[0]["todo"]) == ["gecode"]


def test_final_grid_leaves_out_instances_outside_the_subset(monkeypatch):
    grid = [*SMALL_GRID, {"name": "weing2", "set": "mknap2", "problem": "mkp"}]
    monkeypatch.setattr(bench, "grid_instances", lambda sets=None: (grid, []))
    monkeypatch.setattr(bench, "run", lambda todo, out_dir, **kw: calls.append(todo))
    monkeypatch.setattr("sys.argv", ["bench.py", "final", "--name", "zz-test"])
    calls = []
    bench.main()
    assert {q["name"] for q, _ in calls[0]["gecode"]} == {"weing1", "gap1-1"}


@pytest.mark.parametrize("extra", [["--models", "plain"], ["--time-limit", "15"]])
def test_final_grid_refuses_other_models_and_limits(monkeypatch, extra):
    with pytest.raises(SystemExit):
        final_calls(monkeypatch, *extra)


def test_highs_final_grid_runs_the_locked_highs_variants_at_300_s(monkeypatch):
    grid = [
        {"name": "gap9-1", "set": "gap9", "problem": "gap", "maximise": True},
        {"name": "cb1-01", "set": "cb1", "problem": "mkp"},
        {"name": "cb1-02", "set": "cb1", "problem": "mkp"},
    ]
    calls = []
    monkeypatch.setattr(bench, "grid_instances", lambda sets=None: (grid, []))
    monkeypatch.setattr(bench, "run", lambda todo, out_dir, **kw: calls.append(kw | {"todo": todo}))
    monkeypatch.setattr("sys.argv", ["bench.py", "final-highs", "--name", "zz-test"])
    bench.main()
    assert [(c["run_set"], c["timeout_s"]) for c in calls] == [("highs", 300)]
    expected: dict[str, list[tuple[dict, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert key in bench.HIGHS_CELLS[setting]
        # cb1-02 is outside the HiGHS final grid's instances.
        expected.setdefault(setting, []).extend((q, key) for q in grid[:2])
    assert calls[0]["todo"] == expected
    # The main grid leaves HiGHS out.
    assert not any(s.startswith("highs") for s in bench.final_grid(SMALL_GRID)["main"])


@pytest.mark.skipif(
    not (published.RAW / "mknap2.txt").exists(),
    reason="no OR-Library downloads: run instances/published.py prepare",
)
def test_highs_final_instances_are_in_the_final_grid():
    final = {q["name"] for q in bench.grid_instances()[0] if bench.in_final(q)}
    assert set(bench.HIGHS_FINAL_INSTANCES) <= final


def test_the_ablation_is_retired():
    assert list(bench.RUN_SETS) == ["main", "highs"]
    assert "ablation" not in analysis.SUMMARY_HEADINGS


# --- The analysis ----------------------------------------------------------------------


def runs(rows) -> pd.DataFrame:
    keys = ["problem", "model_key", "configuration", "outcome", "time_s", "effort", "status"]
    t = pd.DataFrame([dict(zip(keys, r, strict=True)) for r in rows])
    t["family"] = t["problem"].map(analysis.family)
    t["limit_s"] = 180
    t["solve_time_s"] = t["time_s"]
    return t


def test_family():
    assert analysis.family("cb1-01") == "cb"
    assert analysis.family("gapa-1") == "gapad"
    assert analysis.family("gap12-1") == "gap"
    assert analysis.family("weing1") == "mknap"


def test_compare_counts_and_ratios():
    t = runs(
        [
            ("cb1-01", "rootcut", "gecode", "solved", 4.0, 400, "OPTIMAL_SOLUTION"),
            ("cb1-01", "lp", "gecode", "solved", 1.0, 4, "OPTIMAL_SOLUTION"),
            ("cb1-02", "rootcut", "gecode", "limit", 180.0, 9000, "SATISFIED"),
            ("cb1-02", "lp", "gecode", "solved", 9.0, 90, "OPTIMAL_SOLUTION"),
        ]
    )
    r = analysis.compare(t, "cb", "gecode", "rootcut", "lp")
    assert (r["solved_a"], r["solved_b"], r["both"]) == (1, 2, 1)
    assert r["time_ratio"] == pytest.approx(4.0)
    assert r["effort_ratio"] == pytest.approx(100.0)
    assert r["solve_ratio"] == pytest.approx(4.0)
    assert analysis._pick(t, "cb", "gecode", ["rootcut", "lp"]) == "lp"


def test_pick_is_the_shared_best_variant():
    # Both keys solve one of two. a is faster on the one it solves, but its other
    # run overran the limit in compilation: by total time b would win (330 against
    # 350); by mean PAR2 a wins, since every unsolved run counts as twice the limit.
    t = runs(
        [
            ("cb1-01", "rootcut", "gecode", "solved", 50.0, 10, "OPTIMAL_SOLUTION"),
            ("cb1-02", "rootcut", "gecode", "limit", 300.0, 10, "SATISFIED"),
            ("cb1-01", "plain", "gecode", "solved", 150.0, 10, "OPTIMAL_SOLUTION"),
            ("cb1-02", "plain", "gecode", "limit", 180.0, 10, "SATISFIED"),
        ]
    )
    assert analysis._pick(t, "cb", "gecode", ["plain", "rootcut"]) == "rootcut"
    assert analysis._pick(t, "cb", "chuffed", ["plain", "rootcut"]) is None


def test_objectives_come_from_the_collector_trace():
    trace = [(0.5, {"objective": 10, "take": [1, 0]}), (1.5, {"objective": 12, "take": [1, 1]})]
    assert analysis.objectives(trace) == [(0.5, 10), (1.5, 12)]
    assert analysis.objectives([]) == []


def test_checks_catch_a_wrong_optimum_and_list_a_known_crash(monkeypatch):
    monkeypatch.setattr(bench, "KNOWN_CRASHES", {("pb5", "plain", "huub-free"): "a crash"})
    t = runs(
        [
            ("pb5", "plain", "huub-free", "error", None, None, "ERROR"),
            ("pb5", "rootcut", "gecode", "solved", 1.0, 5, "OPTIMAL_SOLUTION"),
        ]
    )
    t["objective"] = [None, 12345]
    t["known_optimum"] = 2139
    t["best_known"] = 2139
    t["maximise"] = True
    t["improving"] = True
    t["returncode"] = [-10, 0]
    t["invalid_reason"] = None
    fails, notes = analysis.checks(t)
    assert any("published optimum 2139" in f for f in fails)
    assert any("known crash" in n for n in notes)
    assert not any("huub-free" in f for f in fails)
    monkeypatch.setattr(bench, "KNOWN_CRASHES", {})
    fails, _ = analysis.checks(t)
    assert any("huub-free: error" in f for f in fails)


def test_analysis_reads_a_final_grid_with_one_plain_and_one_blackbox_model():
    t = runs(
        [
            ("cb1-01", "rootcut", "cpsat-free", "solved", 2.0, 20, "OPTIMAL_SOLUTION"),
            ("cb1-01", "lp-noroot", "cpsat-free", "solved", 4.0, 10, "OPTIMAL_SOLUTION"),
            ("cb1-01", "rootcut", "gecode", "solved", 4.0, 400, "OPTIMAL_SOLUTION"),
            ("cb1-01", "lp", "gecode", "solved", 2.0, 4, "OPTIMAL_SOLUTION"),
        ]
    )
    best = analysis.best_table(t).set_index("configuration")
    assert tuple(best.loc["cpsat-free", ["a", "b"]]) == ("rootcut", "lp-noroot")
    assert tuple(best.loc["gecode", ["a", "b"]]) == ("rootcut", "lp")
    pairs = analysis.pairs_table(t)
    assert list(zip(pairs["configuration"], pairs["a"], pairs["b"], strict=True)) == [
        ("gecode", "rootcut", "lp")
    ]
