"""Fast checks for the transition experiment: no search, about 15 s in total.

- the two propagators against brute force (C++ unit tests, 50,000 random
  functions and boxes each);
- the test instances rebuild to the files in the manifest;
- for every arc and every departure time of the test instances, the segments,
  the table and both blackbox evaluators equal the direct evaluation of the
  arrival function;
- the installed blackbox libraries, the ones the models load, prune exactly
  as the relation allows on random boxes;
- the validator accepts the optimal tour and rejects broken ones;
- the run sets name built instances and known models, the final grid
  runs each configuration's locked plain and blackbox models at 300 s and
  leaves HiGHS out, and HiGHS's final grid runs its locked models on its
  instance subset at 300 s;
- the analysis flags conflicting optima, lists memouts, picks the best
  variant as documented, pairs the 300 s runs with the 60 s runs that
  stand in for them, and tabulates configurations with one plain model;
- the cross-check compares Gecode's trees only on solved runs and counts an
  invalid solution or an error in the control as a wrong answer;
- the study import ignores only what cannot move a result, its libraries
  have the recorded source digests, it maps its records to this
  experiment's run sets, and the gaps are the rest.

The solver cross-check is crosscheck.py; `make check` runs both.
"""

from __future__ import annotations

import ctypes
import itertools
import random
import re
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from common import bench as common_bench
from common import solvers
from common import study as common_study
from transitions import analysis, bench, crosscheck, make_instances, study, tdlib, validate

HERE = Path(__file__).resolve().parent
TRANSITIONS = HERE.parent
LIBS = TRANSITIONS / "models" / "blackbox_libs.mzn"


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    """The blackboxes with the unit tests and the arrival probes, built from source."""
    build = tmp_path_factory.mktemp("blackboxes")
    src = TRANSITIONS / "blackboxes"
    subprocess.run(
        ["cmake", "-S", src, "-B", build, "-DTRANSITIONS_TESTS=ON", "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", build, "--parallel"], check=True, capture_output=True)
    return build


@pytest.fixture(scope="session")
def test_instances(tmp_path_factory) -> tuple[Path, list[Path]]:
    out = tmp_path_factory.mktemp("instances")
    files = make_instances.build("test", out=out, quiet=True)
    return out, files


def instance_paths(test_instances) -> list[Path]:
    out, _ = test_instances
    return sorted((out / "test").glob("*.json"))


TEST_NAMES = [
    "ari18r-15_70_A_100_A1-S1",
    "ari18x-15_70_A_100_A1-S1",
    "ari15-15_70_A_A1-S1",
    "ari15-15_70_A_A1-S10",
    "sine-n6-T300-s1",
    "sine-n8-T300-s2",
    "sine-n8-T1000-s1",
]


@pytest.mark.parametrize("program", ["test_tdpwl", "test_tdsine"])
def test_propagators_against_brute_force(built, program):
    r = subprocess.run([built / program], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert re.search(r"\b0 failures", r.stdout), r.stdout


def test_test_instances_match_the_manifest(test_instances):
    out, files = test_instances
    names = {f.name for f in files}
    assert {f"{n}.json" for n in TEST_NAMES} <= names
    checked = [f for f in files if not f.name.endswith(".stats.json")]
    assert make_instances.check(checked, root=out) == []


def _table(path: Path) -> tuple[list[int], list[list[int]]]:
    text = path.read_text()
    start = text.index("arrival_table = [") + len("arrival_table = [")
    values = [int(x) for x in text[start : text.index("];", start)].split(",") if x.strip()]
    rows = re.search(r"table_offset = \[\|(.*?)\|\];", text, re.DOTALL).group(1).split("|")
    return values, [[int(v) for v in row.split(",")] for row in rows]


def _probe(program: Path, args: list[str], times: list[int]) -> list[int]:
    text = f"{len(args)} {' '.join(args)} {len(times)} {' '.join(map(str, times))}\n"
    r = subprocess.run([program], input=text, capture_output=True, text=True, check=True)
    return [int(x) for x in r.stdout.split()]


def _pwl_args(segs: list[tdlib.Segment]) -> list[str]:
    return [str(len(segs))] + [str(v) for s in segs for v in (s.start, s.P, s.Q, s.R)]


@pytest.mark.parametrize("name", TEST_NAMES)
def test_data_agrees_with_direct_evaluation(built, test_instances, name):
    out, _ = test_instances
    path = out / "test" / f"{name}.json"
    inst = tdlib.Instance.load(path)
    table, offset = _table(path.with_name(f"{name}-table.dzn"))
    checked = 0
    for i in range(inst.n + 1):
        lo, hi = inst.depart_window(i)
        times = list(range(lo, hi + 1))
        for j in range(inst.n + 1):
            if not inst.arc_ok(i, j):
                continue
            arc = f"{name} arc {i}->{j}"
            direct = [inst.arrival(i, j, t) for t in times]
            assert all(a <= b for a, b in itertools.pairwise(direct)), f"{arc}: not FIFO"
            segs = inst.segments(i, j)
            assert tdlib.segment_values(segs, lo, hi) == direct, f"{arc}: segments"
            assert table[offset[i][j] : offset[i][j] + len(times)] == direct, f"{arc}: table"
            assert _probe(built / "arrival_probe_pwl", _pwl_args(segs), times) == direct, arc
            if inst.family == "sine":
                coeff = [str(v) for v in inst.coeff[i][j]]
                assert _probe(built / "arrival_probe_sine", coeff, times) == direct, arc
            checked += len(times)
    assert checked > 0


# ---------------------------------------------------------------------------
# The installed libraries
# ---------------------------------------------------------------------------


def _installed(lib: str) -> ctypes.CDLL:
    m = re.search(rf'{lib}_lib\s*=\s*"([^"]+)"', LIBS.read_text())
    assert m, f"{LIBS} names no {lib}_lib: run software/install.sh transitions"
    dll = ctypes.CDLL(m.group(1))
    dll.fzn_init.restype = ctypes.c_void_p
    dll.fzn_init.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t]
    dll.fzn_free.argtypes = [ctypes.c_void_p]
    i64p = ctypes.POINTER(ctypes.c_int64)
    f64p = ctypes.POINTER(ctypes.c_double)
    size = ctypes.c_size_t
    dll.fzn_blackbox.argtypes = [ctypes.c_void_p, i64p, size, f64p, size, i64p, size, f64p, size]
    return dll


def _relation(arrival, box: list[int]) -> list[int]:
    """The bounds-consistent box of before = 1 -> reach >= arr(leave), as tdpwl.cpp states it."""
    b_lo, b_hi, l_lo, l_hi, r_lo, r_hi = box
    out = list(box)
    if b_hi <= 0 or l_lo > l_hi or r_lo > r_hi:
        return out
    earliest = arrival(l_lo)
    fits = earliest <= r_hi
    if b_lo >= 1:
        out[4] = max(r_lo, earliest)
        if fits:
            out[3] = max(t for t in range(l_lo, l_hi + 1) if arrival(t) <= r_hi)
    elif not fits:
        out[1] = 0
    return out


@pytest.mark.parametrize(
    "name", ["ari18r-15_70_A_100_A1-S1", "ari15-15_70_A_A1-S1", "sine-n6-T300-s1"]
)
def test_installed_libraries_prune_as_the_relation_allows(test_instances, name):
    out, _ = test_instances
    inst = tdlib.Instance.load(out / "test" / f"{name}.json")
    libs = {"tdpwl": _installed("tdpwl")}
    if inst.family == "sine":
        libs["tdsine"] = _installed("tdsine")
    rng = random.Random(7)
    arcs = [(i, j) for i in range(inst.n + 1) for j in range(inst.n + 1) if inst.arc_ok(i, j)]
    boxes = pruned = 0
    for i, j in rng.sample(arcs, min(12, len(arcs))):
        lo, hi = inst.depart_window(i)
        top = inst.arrival(i, j, hi) + 5

        def arrival(t, i=i, j=j):
            return inst.arrival(i, j, t)

        for lib, dll in libs.items():
            if lib == "tdpwl":
                args = _pwl_args(inst.segments(i, j))
            else:
                args = [str(v) for v in inst.coeff[i][j]]
            argv = (ctypes.c_char_p * len(args))(*[a.encode() for a in args])
            handle = dll.fzn_init(argv, len(args))
            assert handle, f"{lib} rejected the arguments of {name} arc {i}->{j}"
            try:
                for _ in range(25):
                    b_lo = rng.randint(0, 1)
                    l_lo, l_hi = sorted(rng.randint(lo, hi) for _ in range(2))
                    r_lo, r_hi = sorted(rng.randint(lo, top) for _ in range(2))
                    box = [b_lo, rng.randint(b_lo, 1), l_lo, l_hi, r_lo, r_hi]
                    given = (ctypes.c_int64 * 6)(*box)
                    result = (ctypes.c_int64 * 6)()
                    dll.fzn_blackbox(handle, given, 6, None, 0, result, 6, None, 0)
                    want = _relation(arrival, box)
                    assert list(result) == want, f"{lib} {name} {i}->{j} on {box}"
                    boxes += 1
                    pruned += want != box
            finally:
                dll.fzn_free(handle)
    assert pruned > boxes // 10, f"only {pruned} of {boxes} boxes pruned"


# ---------------------------------------------------------------------------
# Validator and run sets
# ---------------------------------------------------------------------------


def test_validator_accepts_the_optimum_and_rejects_broken_solutions(test_instances):
    out, _ = test_instances
    stem = out / "test" / "sine-n6-T300-s1"
    inst = tdlib.Instance.load(stem.with_suffix(".json"))
    best, order = None, None
    for perm in itertools.permutations(range(inst.n)):
        v = tdlib.earliest_tour(inst, list(perm))
        if v is not None and (best is None or v < best):
            best, order = v, list(perm)
    assert best is not None
    # The earliest schedule of the optimal order, as a solver would print it.
    start, prev, t = [0] * inst.n, inst.n, inst.depot_ready
    for k in order:
        start[k] = max(inst.release[k], inst.arrival(prev, k, t))
        prev, t = k, start[k] + inst.duration[k]
    succ = [0] * (inst.n + 1)
    for a, b in itertools.pairwise([inst.n, *order, inst.n]):
        succ[a] = b + 1
    good = {"succ": succ, "start": start, "depart": inst.depot_ready, "objective": best}
    row = {"data_file": f"{stem}.dzn:{stem}-table.dzn"}

    def check(values):
        return validate.validate(row, {"solution": values})

    assert check(good) is None
    assert check({**good, "objective": best + 3}) is None  # waiting at the end is allowed
    assert "earliest return" in check({**good, "objective": best - 1})
    early = list(start)
    early[order[1]] -= 1
    assert check({**good, "start": early}) is not None
    looped = list(succ)
    looped[order[0]] = order[0] + 1
    assert "one tour" in check({**good, "succ": looped})
    assert "no depart" in check({k: v for k, v in good.items() if k != "depart"})


def _instances(spec: bench.RunSet) -> set[str]:
    return {i for rows in spec.cells.values() for i, _ in rows}


def test_run_sets_name_known_instances_and_models():
    sets = bench.run_sets()
    ari18r = set(bench.suite_instances("ari18r"))
    assert len(ari18r) == 13 and len(bench.suite_instances("ari15")) == 6
    assert _instances(sets["coarse"]) <= ari18r
    assert _instances(sets["lns"]) == {"ari18r-15_70_A_0_A1-S10", "ari18r-20_70_A_0_A1-S10"}
    for spec in sets.values():
        assert {m for rows in spec.cells.values() for _, m in rows} <= set(bench.MODELS)
        assert set(spec.cells) <= set(bench.SETTINGS)
    instances = {*ari18r, *bench.suite_instances("sine")}
    long = sets["long"]
    assert long.timeout_s == 300 and sum(len(rows) for rows in long.cells.values()) == 42
    assert _instances(long) <= instances
    for config, plain, bb in bench.LONG_PAIRS:
        assert {m for _, m in long.cells[config]} <= {plain, bb, "table", "pwl"}
    for key, m in bench.MODELS.items():
        field = ":".join(f"/x/{f}" for f in m.files)
        assert bench.model_key(field) == key
        for f in m.files:
            assert (TRANSITIONS / f).exists()


def test_final_grid_runs_the_locked_models_at_300_s():
    final, prelim = bench.final_run_sets(), bench.run_sets()
    assert list(final) == ["ari18r", "ari15", "sine", "lns", "coarse"]
    for name, spec in final.items():
        assert spec.timeout_s == 300
        assert _instances(spec) == _instances(prelim[name])
    for family in analysis.FAMILIES:
        locked = bench.FINAL_MODELS[family]
        assert list(final[family].cells) == bench.MAIN and set(bench.MAIN) <= set(locked)
        for config, rows in final[family].cells.items():
            plain, bb = locked[config]
            assert {m for _, m in rows} == {plain, bb}
            assert len(rows) == 2 * len(_instances(final[family]))
    lns = bench.FINAL_MODELS["ari18r"]["gecode-lns"]
    assert final["lns"].cells == {
        "gecode-lns": [(i, m) for i in bench.wide_instances() for m in lns]
    }
    # The ablation: the coarse blueprint where the exact one, bb-pwl, is locked.
    assert list(final["coarse"].cells) == bench.LCG
    assert {m for rows in final["coarse"].cells.values() for _, m in rows} == {"bb-pwl-coarse"}
    assert all(bench.FINAL_MODELS["ari18r"][s][1] == "bb-pwl" for s in bench.LCG)
    for locked in bench.FINAL_MODELS.values():
        assert set(locked) <= set(bench.SETTINGS)
        for plain, bb in locked.values():
            assert plain in analysis.PLAIN and not bench.MODELS[plain].blackbox
            assert bb in analysis.BLACKBOX and bench.MODELS[bb].blackbox
    # The locked models differ across ari18r's configurations, so it splits per configuration.
    runs = bench.mzn_runs("ari18r", final["ari18r"])
    assert list(runs) == [f"ari18r/{s}" for s in bench.MAIN]
    assert list(bench.mzn_runs("sine", final["sine"])) == ["sine"]


def test_final_grid_leaves_highs_out():
    final = bench.final_run_sets()
    assert not any(name.startswith("highs") for name in final)
    settings = {s for spec in final.values() for s in spec.cells}
    assert not any(bench.SETTINGS[s].solver == solvers.HIGHS for s in settings)


def test_highs_final_grid_runs_the_locked_models_on_its_instances_at_300_s():
    final, highs = bench.final_run_sets(), bench.highs_final_run_sets()
    prelim = bench.run_sets()
    assert list(highs) == ["highs-ari18r", "highs-ari15", "highs-sine"]
    for family, (plain, bb) in bench.HIGHS_FINAL.items():
        spec = highs[f"highs-{family}"]
        assert spec.timeout_s == 300
        # The run sets the preliminary HiGHS runs use, so the same loaders read them.
        assert set(spec.cells) == set(prelim[f"highs-{family}"].cells)
        instances = bench.HIGHS_FINAL_INSTANCES[family]
        assert set(instances) <= _instances(final[family])
        assert spec.cells == {
            "highs": [(i, m) for i in instances for m in (plain, bb)],
            "highs-noreason": [(i, bb) for i in instances],
        }
        assert not bench.MODELS[plain].blackbox and plain in analysis.PLAIN
        assert bench.MODELS[bb].blackbox and bb in analysis.BLACKBOX
        assert all(bench.SETTINGS[s].solver == solvers.HIGHS for s in spec.cells)
    assert bench.HIGHS_FINAL_INSTANCES["sine"] == bench.suite_instances("sine")
    assert len(bench.HIGHS_FINAL_INSTANCES["ari18r"]) == 5
    assert len(bench.HIGHS_FINAL_INSTANCES["ari15"]) == 2
    assert sum(len(rows) for spec in highs.values() for rows in spec.cells.values()) <= 30


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def _runs(rows: list[tuple], run_set: str = "ari18r", limit_s: int = 60) -> pd.DataFrame:
    """Runs as analysis.load would build them, from (problem, model, config, status, obj, t)."""
    cols = ["problem", "model_key", "configuration", "status", "objective", "time_s"]
    t = pd.DataFrame(rows, columns=cols)
    t["run_set"], t["limit_s"], t["valid"], t["invalid_reason"] = run_set, limit_s, True, None
    t["outcome"] = np.where(t["status"] == "OPTIMAL_SOLUTION", "solved", "limit")
    t["solved"] = t["outcome"] == "solved"
    t["par2"] = np.where(t["solved"], t["time_s"], 2 * limit_s)
    t["solver_name"] = t["configuration"].str.split("-").str[0]
    t["effort"], t["peak_rss_mb"] = 100, 50.0
    return t


def test_analysis_flags_errors_disagreeing_optima_and_tours_below_them():
    opt, sat = "OPTIMAL_SOLUTION", "SATISFIED"
    good = _runs(
        [("a", "pwl", "huub-fixed", opt, 10, 1.0), ("a", "bb-pwl", "huub-fixed", opt, 10, 1)]
    )
    assert analysis.problems(good) == []
    clash = _runs(
        [("a", "pwl", "huub-fixed", opt, 10, 1.0), ("a", "bb-pwl", "huub-free", opt, 11, 1)]
    )
    assert any("different optima" in p for p in analysis.problems(clash))
    below = _runs(
        [("a", "pwl", "huub-fixed", opt, 10, 1.0), ("a", "table", "huub-free", sat, 9, 60)]
    )
    assert any("below the proved optimum" in p for p in analysis.problems(below))
    unsat = _runs([("a", "pwl", "huub-fixed", "UNSATISFIABLE", None, 1.0)])
    assert any("unsatisfiable" in p for p in analysis.problems(unsat))
    memout = _runs([("a", "table", "cpsat-fixed", "ERROR", None, 55.0)])
    memout["outcome"] = "memout"
    assert analysis.problems(memout) == []
    assert analysis.memouts(memout) == ["ari18r/a/table/cpsat-fixed: memout"]
    error = _runs([("a", "table", "cpsat-fixed", "ERROR", None, 1.0)])
    error["outcome"] = "error"
    assert any("error" in p for p in analysis.problems(error))


def test_analysis_picks_the_variant_that_solves_most_then_lowest_par2():
    opt, sat = "OPTIMAL_SOLUTION", "SATISFIED"
    runs = _runs(
        [
            ("a", "pwl", "chuffed-fixed", opt, 5, 9.0),
            ("b", "pwl", "chuffed-fixed", sat, 6, 60),
            ("a", "pwl", "chuffed-free", opt, 5, 2.0),
            ("b", "pwl", "chuffed-free", sat, 6, 60),
            ("a", "table", "chuffed-free", opt, 5, 30.0),
            ("b", "table", "chuffed-free", opt, 6, 30.0),
        ]
    )
    assert analysis.best_variant(runs, ["table", "pwl"]) == ("table", "chuffed-free")
    assert analysis.best_variant(runs, ["pwl"]) == ("pwl", "chuffed-free")
    a = analysis.runs_of(runs, ("pwl", "chuffed-fixed"))
    b = analysis.runs_of(runs, ("pwl", "chuffed-free"))
    assert analysis.compare(a, b) == pytest.approx(
        {"both_solved": 1, "speedup": 4.5, "effort_ratio": 1}
    )


def test_pairs_table_shows_a_configuration_with_one_plain_model():
    opt, sat = "OPTIMAL_SOLUTION", "SATISFIED"
    runs = _runs(
        [
            ("a", "table", "gecode-fixed", opt, 5, 8.0),
            ("a", "bb-pwl", "gecode-fixed", opt, 5, 2.0),
            ("a", "pwl", "huub-free", sat, 6, 300),
            ("a", "bb-pwl", "huub-free", opt, 5, 3.0),
        ],
        limit_s=300,
    )
    runs["family"] = "ari18r"
    tex = analysis.pairs_tex(analysis.pairs(runs))
    assert "IGP-18 & gecode-fixed & 1 & -- & 1 & 1 & 4.0 & -- & -- \\\\" in tex
    assert " & huub-free & -- & 0 & 1 & -- & -- & 0 & -- \\\\" in tex


def test_long_pairs_the_rerun_side_with_the_side_that_finished_at_60_s():
    opt, sat = "OPTIMAL_SOLUTION", "SATISFIED"
    a, b, c = "ari18r-a", "ari18r-b", "ari18r-c"
    main = _runs(
        [
            (a, "bb-pwl", "chuffed-fixed", opt, 7, 3.0),  # finished: not rerun
            (b, "bb-pwl", "chuffed-fixed", sat, 9, 60),  # rerun below
            (c, "bb-pwl", "chuffed-fixed", sat, 9, 60),  # not rerun, not finished
            (a, "pwl", "huub-free", opt, 7, 2.0),
        ]
    )
    long = _runs(
        [
            (a, "pwl", "chuffed-fixed", opt, 7, 200.0),
            (b, "pwl", "chuffed-fixed", sat, 10, 300),
            (b, "bb-pwl", "chuffed-fixed", opt, 8, 100.0),
            (c, "pwl", "chuffed-fixed", sat, 9, 300),
            (a, "bb-pwl", "huub-free", opt, 7, 50.0),
        ],
        run_set="long",
        limit_s=300,
    )
    t = analysis.long(pd.concat([main, long], ignore_index=True))
    got = {
        (r.configuration, r.problem): (r.plain_limit_s, r.plain_solved, r.bb_limit_s, r.bb_solved)
        for r in t.itertuples()
    }
    assert got == {
        ("chuffed-fixed", a): (300, True, 60, True),
        ("chuffed-fixed", b): (300, False, 300, True),
        ("huub-free", a): (60, True, 300, True),
    }
    tex = analysis.long_tex(t)
    assert "3.0\\,s$^*$" in tex and "t/o (10)" in tex and "100.0\\,s " in tex


def test_study_import_ignores_only_comments_layout_and_the_library_path(tmp_path):
    theirs, mine = tmp_path / "a.mzn", tmp_path / "b.mzn"
    theirs.write_text(
        "% study\nfunction ann: lib(list of string: a) =\n"
        '    blackbox_dll(mzn_resolve_blackbox_source("../blackbox/lib/tdpwl", true), a);\n'
    )
    mine.write_text(
        'include "blackbox_libs.mzn";\nfunction ann: lib(list of string: a) = blackbox_dll(tdpwl_lib, a);\n'
    )
    assert common_study.model_text(theirs) == common_study.model_text(mine)
    mine.write_text("function ann: lib(list of string: a) = blackbox_dll(tdpwl_lib, a ++ a);\n")
    assert common_study.model_text(theirs) != common_study.model_text(mine)


@pytest.mark.parametrize("name", ["tdpwl", "tdsine"])
def test_study_libraries_have_the_recorded_source_digests(name):
    lib = common_study.DEFAULT_SOURCE / study.STUDY_DIR / "blackbox" / "lib"
    libs = sorted(lib.glob(f"lib{name}.*")) if lib.exists() else []
    if not libs:
        pytest.skip(f"no study library under {lib}")
    assert study._check_library(libs[0]) == []


def test_study_data_files_may_differ_only_in_the_generator_comment(tmp_path):
    theirs, mine = tmp_path / "a.dzn", tmp_path / "b.dzn"
    theirs.write_text("% made by the study\nn = 3;\n")
    mine.write_text("% made here\nn = 3;\n")
    name = "instances/ari18r/x.dzn"
    assert study._check_data(name, theirs, mine) == []
    mine.write_text("% made here\nn = 4;\n")
    assert study._check_data(name, theirs, mine) == [f"{name}: differs from {mine}"]
    assert "not built" in study._check_data(name, theirs, tmp_path / "none.dzn")[0]
    assert study._check_data("models/td-pwl.mzn", theirs, mine) is None


def test_study_records_map_to_this_experiments_run_sets():
    def record(limit, **kw):
        r = {"config": "pwl", "solver": "huub", "search": "free", "labels": {"family": "ari18r"}}
        return r | kw | {"identity": {"time_limit_s": float(limit)}}

    assert study.limit(record(300)) == 300
    assert study.run_set(record(300)) == "long"
    assert study.run_set(record(60)) == "ari18r"
    assert study.run_set(record(20, labels={"family": "ari15"})) == "ari15"
    assert study.run_set(record(60, config="bb-pwl-coarse")) == "coarse"
    assert study.run_set(record(60, solver="gecode", search="lns")) == "lns"
    assert study.configuration(record(300)) == "huub-free"
    assert study.configuration(record(60, solver="gecode", search="lns")) == "gecode-lns"


def test_study_long_runs_must_be_the_long_run_set():
    def record(instance, model, setting):
        solver, search = setting.split("-")
        r = {"instance": instance, "config": model, "solver": solver, "search": search}
        return r | {"identity": {"time_limit_s": 300.0}}

    cells = bench.run_sets()["long"].cells
    records = [record(i, m, s) for s, rows in cells.items() for i, m in rows]
    assert study.check_long(records) == []
    extra = record("ari18r-15_70_A_0_A1-S10", "table", "cpsat-free")
    problems = study.check_long([*records[1:], extra])
    assert len(problems) == 2
    assert "'table', 'cpsat-free'): in the study's long runs" in problems[0]
    assert problems[1].startswith(str((*cells["gecode-fixed"][0], "gecode-fixed")))
    assert problems[1].endswith("in bench.LONG, not in the study's long runs")


def test_a_run_set_is_one_mzn_bench_run_unless_its_settings_differ():
    sets = bench.run_sets()
    ari18r = bench.mzn_runs("ari18r", sets["ari18r"])
    assert list(ari18r) == ["ari18r"]
    run = ari18r["ari18r"]
    assert run.settings == bench.MAIN and run.models == bench.IGP_MODELS
    assert run.rows == [(i, m) for i in bench.suite_instances("ari18r") for m in bench.IGP_MODELS]
    lns = bench.mzn_runs("lns", sets["lns"])["lns"]
    assert lns.settings == ["gecode-lns"] and lns.models == bench.IGP_MODELS
    long = bench.mzn_runs("long", sets["long"])
    assert list(long) == [f"long/{s}" for s in bench.LONG]
    assert long["long/huub-free"] == bench.MznRun(bench.LONG["huub-free"], ["huub-free"], [])
    split = bench.mzn_runs("lns", sets["lns"], split=True)
    assert split == {"lns/gecode-lns": bench.MznRun(lns.rows, ["gecode-lns"], [])}


def test_gaps_are_the_grid_without_the_imported_runs():
    cells = bench.grid(["i1", "i2"], ["table", "bb-pwl"], ["huub-fixed", "cpsat-free"])
    done = {
        ("i1", "table", "huub-fixed", 60),
        ("i2", "table", "huub-fixed", 60),
        ("i1", "bb-pwl", "huub-fixed", 60),
        ("i2", "bb-pwl", "huub-fixed", 60),
        ("i1", "table", "cpsat-free", 300),  # another limit: not a stand-in
    }
    todo = common_bench.gaps({"s": bench.RunSet(cells, 60)}, done)
    rows = [("i1", "table"), ("i1", "bb-pwl"), ("i2", "table"), ("i2", "bb-pwl")]
    assert todo == {"s": bench.RunSet({"cpsat-free": rows}, 60)}
    assert bench.mzn_runs("s", todo["s"], split=True) == {
        "s/cpsat-free": bench.MznRun(rows, ["cpsat-free"], [])
    }


def test_gaps_of_the_long_run_set_are_its_cells_at_300_s():
    sets = {"long": bench.run_sets()["long"]}
    cells = sets["long"].cells
    every = {(i, m, s, 300) for s, rows in cells.items() for i, m in rows}
    assert common_bench.gaps(sets, every) == {}
    at_60 = {(i, m, s, 60) for i, m, s, _ in every}
    assert common_bench.gaps(sets, at_60) == sets
    one = cells["cpsat-free"][0]
    left = common_bench.gaps(sets, every - {(*one, "cpsat-free", 300)})
    assert left == {"long": bench.RunSet({"cpsat-free": [one]}, 300)}


# ---------------------------------------------------------------------------
# Cross-check
# ---------------------------------------------------------------------------


def _crosscheck_runs(rows: list[tuple]) -> pd.DataFrame:
    """Runs as crosscheck.py collects them, from (problem, model, config, outcome, status,
    objective, nodes, valid)."""
    cols = ["problem", "model_key", "configuration", "outcome", "status", "objective", "nodes"]
    t = pd.DataFrame(rows, columns=[*cols, "valid"])
    t["invalid_reason"] = np.where(t["valid"], None, "bad tour")
    return t


def test_crosscheck_compares_gecode_trees_only_where_both_models_solved():
    opt, sat = "OPTIMAL_SOLUTION", "SATISFIED"
    runs = _crosscheck_runs(
        [
            ("a", "table", "gecode-fixed", "solved", opt, 10, 500, True),
            ("a", "pwl", "gecode-fixed", "solved", opt, 10, 500, True),
            ("a", "bb-pwl", "gecode-fixed", "limit", sat, 12, 9000, True),
            ("a", "bb-pwl", "huub-free", "solved", opt, 10, 40, True),
        ]
    )
    assert crosscheck.check(runs, runs.iloc[:0], {"a": 10}) == [
        f"control: {s} gave no wrong answer with an incomplete blueprint"
        for s in crosscheck.MUST_FAIL_CONTROL
    ]
    runs.loc[1, "nodes"] = 501
    assert any("trees differ" in p for p in crosscheck.check(runs, runs.iloc[:0], {"a": 10}))


def test_crosscheck_control_counts_invalid_solutions_and_errors_as_wrong_answers():
    opt = "OPTIMAL_SOLUTION"
    control = _crosscheck_runs(
        [
            ("a", "bb-pwl-incomplete", "chuffed-fixed", "invalid", opt, 10, 5, False),
            ("a", "bb-pwl-incomplete", "huub-free", "error", "ERROR", None, None, True),
            ("a", "bb-pwl-incomplete", "cpsat-free", "solved", opt, 9, 5, True),
            ("a", "bb-pwl-incomplete", "huub-fixed", "solved", opt, 10, 5, True),
            ("a", "bb-pwl-incomplete", "highs", "solved", opt, 11, 5, True),
        ]
    )
    assert crosscheck.wrong_answers(control, {"a": 10}) == [
        "a/bb-pwl-incomplete/chuffed-fixed: invalid solution",
        "a/bb-pwl-incomplete/huub-free: error",
        "a/bb-pwl-incomplete/cpsat-free: optimum 9.0, expected 10",
        "a/bb-pwl-incomplete/highs: optimum 11.0, expected 10",
    ]
    assert crosscheck.check(control.iloc[:0], control, {"a": 10}) == []
