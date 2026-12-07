"""Tests of the planning and scheduling experiment: data, validator, reference, root cut, harness.

The blackbox is lp-relaxation's, and its brute-force test and mutants run in
lp-relaxation's checks. The tests here need the converted instances (run
`instances/hooker.py prepare`; the Makefile's check does) and the pinned
HiGHS in software/install; the compile test needs the pinned MiniZinc and
solvers.
"""

from __future__ import annotations

import copy
import json
import random
import shutil
import subprocess
import zipfile
from pathlib import Path

import analysis
import bench
import hooker
import lpsolve
import lpstats
import pandas as pd
import pytest
import reference
import validate

from common import solvers

HERE = Path(__file__).resolve().parent.parent
REPO = HERE.parent
MINIZINC = REPO / "software" / "install" / "bin" / "minizinc"

needs_instances = pytest.mark.skipif(
    not hooker.path_of("df14j3m1").exists(),
    reason="no converted instances: run instances/hooker.py prepare",
)

# df14j3m1's optimum, proved by every configuration of the prototype and by the MIP.
DF14 = {
    "objective": 366,
    "machine": [2, 1, 1, 1, 1, 3, 2, 3, 3, 1, 1, 1, 1, 2],
    "start_time": [10, 11, 49, 3, 62, 14, 0, 36, 46, 36, 20, 23, 49, 44],
}


def data(name: str) -> dict:
    return validate.parse_dzn(hooker.path_of(name))


def mutated(**changes) -> dict:
    sol = copy.deepcopy(DF14)
    for k, (j, v) in changes.items():
        if k == "objective":
            sol[k] = v
        else:
            sol[k][j] = v
    return sol


def brute_capacity(d: dict, sol: dict) -> bool:
    """The capacity of every facility at every time point, counted directly."""
    for f in range(d["n_machines"]):
        for t in range(max(d["deadline"]) + 1):
            used = sum(
                d["demand"][f][j]
                for j in range(d["n_jobs"])
                if sol["machine"][j] == f + 1
                and sol["start_time"][j] <= t < sol["start_time"][j] + d["duration"][f][j]
            )
            if used > d["capacity"][f]:
                return False
    return True


# --- Instances -------------------------------------------------------------------------


OPL = """
JobCount = 2;
MachineCount = 2;
machjob = [[<3 4 10> <2 5 7>], [<1 2 3> <6 7 8>]];
Limit = [10, 9];
job = [<0 5> <1 8>];
"""


def test_parse_opl():
    d = hooker.parse(OPL)
    assert d["n_jobs"] == 2 and d["n_machines"] == 2
    assert d["duration"] == [[3, 2], [1, 6]]
    assert d["demand"] == [[4, 5], [2, 7]]
    assert d["cost"] == [[10, 7], [3, 8]]
    assert d["capacity"] == [10, 9]
    assert (d["release"], d["deadline"]) == ([0, 1], [5, 8])


def test_converted_dzn_round_trips(tmp_path):
    d = hooker.parse(OPL)
    path = tmp_path / "x.dzn"
    path.write_text(hooker.instance_dzn("x", d))
    assert validate.parse_dzn(path) == d


def test_fetch_rejects_a_wrong_archive(tmp_path, monkeypatch):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("c10j2m1.dat", OPL)
    monkeypatch.setattr(hooker, "ZIP", tmp_path / "raw" / "planningandscheduling.zip")
    with pytest.raises(SystemExit, match="SHA-256"):
        hooker.fetch(bad)
    assert not hooker.ZIP.exists()


@needs_instances
def test_every_instance_is_converted_and_has_root_duals():
    names = hooker.names()
    assert len(names) == 335
    assert set(hooker.read_duals()) == set(names)
    for name in bench.select(bench.DEFAULT_SETS + ["crosscheck"]):
        assert hooker.rootcut_path_of(name).exists(), name


# --- The validator -----------------------------------------------------------------------


@needs_instances
def test_validator_accepts_the_optimum_and_rejects_mutations():
    d = data("df14j3m1")
    assert validate.check_solution(d, DF14) is None
    assert "costs" in validate.check_solution(d, mutated(objective=(0, 365)))
    assert "before its release" in validate.check_solution(d, mutated(start_time=(6, -1)))
    assert "after its deadline" in validate.check_solution(d, mutated(start_time=(13, 87)))
    assert "does not exist" in validate.check_solution(d, mutated(machine=(0, 4)))
    assert "does not exist" in validate.check_solution(d, mutated(machine=(0, 0)))
    assert "wrong length" in validate.check_solution(
        d, DF14 | {"start_time": DF14["start_time"][:-1]}
    )
    # Move one job within its window until the direct count finds an overload.
    crowd = next(
        sol
        for j in range(d["n_jobs"])
        for t in range(
            d["release"][j], d["deadline"][j] - d["duration"][DF14["machine"][j] - 1][j] + 1
        )
        if not brute_capacity(d, sol := mutated(start_time=(j, t)))
    )
    assert "uses" in validate.check_solution(d, crowd)
    assert "below the reference optimum" in validate.check(d, DF14, optimum=367)
    assert validate.check(d, DF14, optimum=366) is None


@needs_instances
def test_event_sweep_agrees_with_time_points():
    """The validator's sweep against a direct count on 2000 random schedules of df14j3m1."""
    d = data("df14j3m1")
    rng = random.Random(14)
    agree = overloads = checked = 0
    for _ in range(2000):
        machine = [rng.randint(1, d["n_machines"]) for _ in range(d["n_jobs"])]
        start = [
            rng.randint(
                d["release"][j], max(d["release"][j], d["deadline"][j] - d["duration"][f - 1][j])
            )
            for j, f in enumerate(machine)
        ]
        if any(
            start[j] + d["duration"][f - 1][j] > d["deadline"][j] for j, f in enumerate(machine)
        ):
            continue
        sol = {"machine": machine, "start_time": start}
        sol["objective"] = sum(d["cost"][f - 1][j] for j, f in enumerate(machine))
        brute = brute_capacity(d, sol)
        checked += 1
        overloads += not brute
        agree += (validate.check_solution(d, sol) is None) == brute
    assert checked > 100 and overloads > 0 and checked - overloads > 0
    assert agree == checked


def test_validator_picks_the_instance_among_the_data_files():
    inst = hooker.path_of("df14j3m1")
    files = bench.data_files(inst, hooker.rootcut_path_of("df14j3m1"), "lp-rootcut", "gecode")
    assert validate.instance_file(files) == inst
    files = bench.data_files(inst, hooker.rootcut_path_of("df14j3m1"), "lp-cold", "chuffed")
    assert validate.instance_file(files) == inst


# --- The reference MIP and the root cut ----------------------------------------------------


def test_lpsolve_columns_matches_dense():
    dense = lpsolve.solve([1, 1], [[1, 2], [3, 1]], "LL", [4, 6], [0, 0], [10, 10])
    sparse = lpsolve.solve_columns(
        [1, 1], [[(0, 1), (1, 3)], [(0, 2), (1, 1)]], "LL", [4, 6], [0, 0], [10, 10]
    )
    assert sparse.status == dense.status == "optimal"
    assert sparse.objective == pytest.approx(dense.objective) == pytest.approx(2.8)


@needs_instances
def test_reference_mip_proves_df14j3m1():
    r = reference.solve(data("df14j3m1"), 120)
    assert (r["status"], r["objective"]) == ("optimal", 366)
    assert validate.check_solution(data("df14j3m1"), r["schedule"]) is None


@needs_instances
def test_reference_mip_finds_de10j3m2_infeasible():
    assert reference.solve(data("de10j3m2"), 120)["status"] == "infeasible"


@pytest.fixture(scope="module")
def small_optima() -> dict[str, int]:
    """The MIP optima of the feasible cross-check instances."""
    out = {}
    for name in bench.CROSSCHECK:
        r = reference.solve(data(name), 120)
        assert r["status"] in reference.ANSWERED, name
        if r["status"] == "optimal":
            out[name] = r["objective"]
    return out


@needs_instances
@pytest.mark.parametrize("name", bench.CROSSCHECK)
def test_root_cut_bound_is_at_most_the_optimum(name, small_optima):
    """Both the committed duals' cut and a fresh root LP stay at or below the MIP optimum."""
    d = data(name)
    committed = hooker.read_duals()[name]
    fresh = hooker.root_lp(d)
    if name not in small_optima:
        assert committed["status"] == fresh["status"] == "infeasible"
        return
    opt = small_optima[name]
    assert committed["status"] == fresh["status"] == "optimal"
    assert all(y <= 0 for y in committed["dual"][d["n_jobs"] :])
    assert hooker.cut_bound(d, committed) <= opt
    assert hooker.cut_bound(d, fresh) <= opt
    assert fresh["lp"] <= opt + 1e-6


@needs_instances
def test_root_cut_holds_at_the_optimum():
    """The committed cut, as root-cut.mzn states it, holds for df14j3m1's optimal schedule."""
    d = data("df14j3m1")
    cut = hooker.read_duals()["df14j3m1"]
    n = d["n_jobs"]
    rhs = sum(cut["dual"][:n]) + sum(
        y * d["capacity"][f] * (b - a)
        for y, (f, a, b) in zip(cut["dual"][n:], cut["windows"], strict=True)
    )
    for j, f1 in enumerate(DF14["machine"]):
        f = f1 - 1
        reduced = hooker.SCALE * d["cost"][f][j] - cut["dual"][j]
        for y, (wf, a, b) in zip(cut["dual"][n:], cut["windows"], strict=True):
            if wf == f and d["release"][j] >= a and d["deadline"][j] <= b:
                reduced -= y * d["duration"][f][j] * d["demand"][f][j]
        rhs += reduced
    assert hooker.SCALE * DF14["objective"] >= rhs


# --- The models -----------------------------------------------------------------------------


def compile_model(setting: str, key: str, name: str, out: Path) -> subprocess.CompletedProcess:
    msc = solvers.pinned_config(bench.SETTINGS[setting].solver)
    data_files = bench.data_files(hooker.path_of(name), hooker.rootcut_path_of(name), key, setting)
    return subprocess.run(
        [str(MINIZINC), "--solver", str(msc), "-c", "--fzn", str(out / f"{setting}-{key}.fzn"),
         "--ozn", str(out / f"{setting}-{key}.ozn"),
         *bench.model_files(key).split(":"), *data_files.split(":")],
        capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip


@needs_instances
@pytest.mark.skipif(not MINIZINC.exists(), reason="no MiniZinc in software/install")
@pytest.mark.parametrize("setting", list(bench.SETTINGS))
def test_every_model_compiles(setting, tmp_path):
    """Every model key compiles for every configuration's solver on e10j2m1."""
    if not (REPO / "lp-relaxation" / "models" / "blackbox_libs.mzn").exists():
        pytest.skip("no blackbox_libs.mzn: run software/install.sh lp_relaxation")
    for key in bench.MODELS:
        r = compile_model(setting, key, "e10j2m1", tmp_path)
        assert r.returncode == 0, f"{setting} {key}: {r.stderr[-2000:]}"
        fzn = (tmp_path / f"{setting}-{key}.fzn").read_text()
        assert ("lp_bb" in fzn) == bench.MODELS[key].lp, (setting, key)


@needs_instances
@pytest.mark.skipif(not MINIZINC.exists(), reason="no MiniZinc in software/install")
@pytest.mark.parametrize("key", ["plain", "lp-rootcut"])
def test_solver_output_passes_the_validator(key):
    """A solver's own output, in the names the models print, passes the collector's validator."""
    if not (REPO / "lp-relaxation" / "models" / "blackbox_libs.mzn").exists():
        pytest.skip("no blackbox_libs.mzn: run software/install.sh lp_relaxation")
    name = "df14j3m1"
    msc = solvers.pinned_config(solvers.CHUFFED)
    data = bench.data_files(hooker.path_of(name), hooker.rootcut_path_of(name), key, "chuffed")
    r = subprocess.run(
        [str(MINIZINC), "--solver", str(msc), "--output-mode", "json", "--output-objective",
         *bench.model_files(key).split(":"), *data.split(":")],
        capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr[-2000:]
    solutions = [json.loads(s) for s in r.stdout.split("----------")[:-1]]
    assert solutions, r.stdout
    final = solutions[-1] | {"objective": solutions[-1]["_objective"]}
    assert final["objective"] == 366
    check = validate.validator({name: 366})
    row = {"data_file": data}
    for sol in solutions:
        assert check(row, {"solution": sol | {"objective": sol["_objective"]}}) is None
    assert check(row, {"solution": final | {"start_time": final["start_time"][::-1]}})


# --- The harness ------------------------------------------------------------------------------


def test_every_model_key_round_trips():
    inst, cut = Path("/x/hooker/a.dzn"), Path("/x/rootcut/a.dzn")
    for setting in bench.SETTINGS:
        for key, m in bench.MODELS.items():
            models = bench.model_files(key)
            files = bench.data_files(inst, cut, key, setting)
            assert bench.model_key(models, files) == key
            assert ("ps-lp.mzn" in models) == m.lp
            assert (str(cut) in files) == m.root_cut == ("root-cut.mzn" in models)
            assert ("jobs.dzn" in files) == (setting == "gecode")


def test_model_files_exist():
    for key in bench.MODELS:
        for f in bench.model_files(key).split(":"):
            assert Path(f).exists(), f
        for v in bench.MODELS[key].variants:
            assert (bench.VARIANTS_DIR / f"{v}.dzn").exists()
    for s in bench.SETTINGS.values():
        for name in s.search:
            assert (bench.SEARCH_DIR / f"{name}.dzn").exists()


def test_every_configuration_is_seeded(tmp_path):
    if not shutil.which("sh") or not (REPO / "software" / "install").exists():
        pytest.skip("no software/install")
    for name in bench.SETTINGS:
        c = bench.configuration(name, tmp_path)
        assert c.random_seed == bench.SEED
        assert c.free_search == bench.SETTINGS[name].free
        assert (tmp_path / "solvers" / f"{name}.sh").read_text().count("LP_BB_STATS=1") == 1


def test_sets_and_grid():
    assert len(bench.select(bench.DEFAULT_SETS)) == 20
    assert bench.select(["main"], ["c10j2m1", "c24j3m1"])[-1] == "c10j2m1"
    assert "gecode-assign" not in bench.GRID_SETTINGS
    assert len(bench.GRID_SETTINGS) == 7


def test_final_grid_is_locked():
    names = bench.select(bench.DEFAULT_SETS)
    grid = bench.final_grid(names)
    assert set(grid) == {"main", "ablation"}
    assert all(spec.timeout_s == 300 for spec in grid.values())
    # One plain and one blackbox model per grid configuration, each a model key.
    assert set(bench.FINAL_MODELS) == set(bench.GRID_SETTINGS)
    for setting, (plain, blackbox) in bench.FINAL_MODELS.items():
        assert not bench.MODELS[plain].lp and bench.MODELS[blackbox].lp, setting
        assert grid["main"].cells[setting] == [(n, k) for n in names for k in (plain, blackbox)]
    # The ablation's variants are variants of lp, in the configurations that lock lp.
    assert set(grid["ablation"].cells) == {
        s for s, (_, blackbox) in bench.FINAL_MODELS.items() if blackbox == "lp"
    }
    assert bench.FINAL_ABLATION == ["lp-bound", "lp-cold"]
    for rows in grid["ablation"].cells.values():
        assert rows == [(n, k) for n in names for k in bench.FINAL_ABLATION]
    for key in bench.FINAL_ABLATION:
        m = bench.MODELS[key]
        assert m.lp and not m.root_cut and m.variants


def test_highs_final_grid_runs_the_locked_highs_variants_at_300_s():
    grid = bench.final_highs_grid()
    assert list(grid) == ["highs"]  # the run set the analyses read for HiGHS
    spec = grid["highs"]
    assert spec.timeout_s == 300
    assert set(bench.HIGHS_FINAL_INSTANCES) <= set(bench.select(bench.DEFAULT_SETS))
    expected: dict[str, list[tuple[str, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert key in bench.HIGHS_CELLS[setting]
        expected.setdefault(setting, []).extend((n, key) for n in bench.HIGHS_FINAL_INSTANCES)
    assert spec.cells == expected
    # The main grid leaves HiGHS out.
    for spec in bench.final_grid(bench.select(bench.DEFAULT_SETS)).values():
        assert not any(s.startswith("highs") for s in spec.cells)


def test_parse_stats():
    line = (
        "x\nlp_bb calls=12 lp_solves=10 iterations=40 failures=2 farkas=1 tightened=3 "
        "fixings=7 skips=0 lp_s=0.0012 call_s=0.0020\n"
    )
    s = lpstats.parse_stats(line)
    assert s["lp_calls"] == 12 and s["lp_iterations"] == 40 and s["lp_fixings"] == 7
    assert s["lp_s"] == pytest.approx(0.0012) and s["lp_call_s"] == pytest.approx(0.002)
    assert lpstats.parse_stats("no counters") == {}


def test_parse_stats_is_lp_relaxations():
    # One parser for the one library: loaded from lp-relaxation/lpstats.py.
    assert lpstats.parse_stats.__module__ == "lp_relaxation_lpstats"
    assert lpstats.ENV == {"LP_BB_STATS": "1"}


def test_reference_file_round_trips(tmp_path):
    path = tmp_path / "reference.csv"
    reference.save(
        {
            "a": {"instance": "a", "status": "optimal", "objective": 5, "seconds": 1.0,
                  "time_limit": 60, "columns": 9},
            "b": {"instance": "b", "status": "infeasible", "objective": None, "seconds": 0.1,
                  "time_limit": 60, "columns": 3},
        },
        path,
    )  # fmt: skip
    assert reference.optima(path) == {"a": 5}
    assert reference.infeasible(path) == {"b"}


# --- The analysis -------------------------------------------------------------------------------


def runs(rows) -> pd.DataFrame:
    keys = ["problem", "model_key", "configuration", "outcome", "status", "objective", "time_s",
            "nodes"]  # fmt: skip
    t = pd.DataFrame([dict(zip(keys, r, strict=True)) for r in rows])
    t["size"] = t["problem"].map(analysis.size)
    t["limit_s"] = 180
    t["solve_time_s"] = t["time_s"]
    t["flat_time_s"] = 0.2
    t["failures"] = t["nodes"]
    t["improving"] = True
    t["returncode"] = 0
    t["invalid_reason"] = None
    return t


def test_size():
    assert analysis.size("e35j7m3") == "e35j7"
    assert analysis.size("df14j3m1") == "df14j3"
    assert sorted(["e35j7", "c24j3", "de24j3"], key=analysis.size_key) == [
        "c24j3",
        "de24j3",
        "e35j7",
    ]


def test_compare_counts_ratios_and_cost_at_timeout():
    t = runs(
        [
            ("e35j7m1", "rootcut", "chuffed", "limit", "SATISFIED", 750, 180.0, 800000),
            ("e35j7m1", "lp-rootcut", "chuffed", "solved", "OPTIMAL_SOLUTION", 741, 2.0, 17000),
            ("e35j7m2", "rootcut", "chuffed", "solved", "OPTIMAL_SOLUTION", 767, 8.0, 40000),
            ("e35j7m2", "lp-rootcut", "chuffed", "solved", "OPTIMAL_SOLUTION", 767, 2.0, 4000),
            ("e35j7m3", "rootcut", "chuffed", "limit", "SATISFIED", 728, 180.0, 1),
            ("e35j7m3", "lp-rootcut", "chuffed", "limit", "SATISFIED", 730, 180.0, 1),
        ]
    )
    r = analysis.compare(t, "e35j7", "chuffed", "rootcut", "lp-rootcut")
    assert (r["solved_a"], r["solved_b"], r["both"]) == (1, 2, 1)
    assert r["wall_ratio"] == pytest.approx(4.0)
    assert r["nodes_ratio"] == pytest.approx(10.0)
    assert (r["better_a"], r["better_b"]) == (1, 1)
    assert analysis._pick(t, "e35j7", "chuffed", ["rootcut", "lp-rootcut"]) == "lp-rootcut"


def test_pick_is_the_shared_best_variant():
    # Both keys prove one of two. rootcut is faster on the one it proves, but its
    # other run overran the limit in compilation: by total wall time plain would
    # win (330 against 350); by mean PAR2 rootcut wins, since every unproved run
    # counts as twice the limit.
    t = runs(
        [
            ("e35j7m1", "rootcut", "chuffed", "solved", "OPTIMAL_SOLUTION", 741, 50.0, 10),
            ("e35j7m2", "rootcut", "chuffed", "limit", "SATISFIED", 800, 300.0, 10),
            ("e35j7m1", "plain", "chuffed", "solved", "OPTIMAL_SOLUTION", 741, 150.0, 10),
            ("e35j7m2", "plain", "chuffed", "limit", "SATISFIED", 800, 180.0, 10),
        ]
    )
    assert analysis._pick(t, "e35j7", "chuffed", ["plain", "rootcut"]) == "rootcut"
    assert analysis._pick(t, "e35j7", "gecode", ["plain", "rootcut"]) is None


def test_objectives_come_from_the_collector_trace():
    trace = [(0.5, {"objective": 760, "s": [0]}), (1.5, {"objective": 741, "s": [1]})]
    assert analysis.objectives(trace) == [(0.5, 760), (1.5, 741)]


def test_checks_catch_wrong_answers():
    t = runs(
        [
            ("df14j3m1", "plain", "gecode", "solved", "OPTIMAL_SOLUTION", 365, 1.0, 5),
            ("df14j3m1", "lp", "gecode", "solved", "OPTIMAL_SOLUTION", 366, 1.0, 5),
            ("c10j2m1", "plain", "chuffed", "solved", "UNSATISFIABLE", None, 1.0, 5),
            ("de10j3m2", "plain", "chuffed", "solved", "UNSATISFIABLE", None, 1.0, 5),
            ("e35j7m1", "lp", "huub", "error", "ERROR", None, 1.0, 5),
        ]
    )
    ref = {
        "df14j3m1": {"status": "optimal", "objective": 366},
        "c10j2m1": {"status": "optimal", "objective": 204},
        "de10j3m2": {"status": "infeasible", "objective": None},
    }
    fails, _ = analysis.checks(t, ref)
    assert any("reference optimum 366" in f for f in fails)
    assert any("different answers" in f for f in fails)
    assert any(f.startswith("c10j2m1/plain/chuffed: unsatisfiable") for f in fails)
    assert not any(f.startswith("de10j3m2") for f in fails)
    assert any(f.startswith("e35j7m1/lp/huub: error") for f in fails)


def test_unsat_without_a_reference_fails():
    t = runs([("e40j8m2", "lp", "chuffed", "solved", "UNSATISFIABLE", None, 1.0, 5)])
    fails, _ = analysis.checks(t, {})
    assert any("no reference" in f for f in fails)
