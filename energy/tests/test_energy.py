"""Fast checks for the fixed-energy experiment: no search, about 30 s in total.

- the C++ brute-force test of the propagator (tests/test_energy_bb.cpp):
  50,000 random resources enumerated exhaustively, in exact and weak mode;
- the installed library, the one the models load, detects an overload that
  only the exact energies show, and leaves bounds beyond 2^30 alone;
- the instances regenerate to the committed files, and the PSPLIB files
  match their checksums;
- the validator accepts optimal solutions and rejects broken ones;
- the run sets name existing instances, models and searches;
- the final grid runs every cell at 300 s, with exactly the locked plain and
  blackbox models per configuration and family, plus the ablation;
- the analysis flags conflicting optima, lists a known solver bug instead
  of failing on it, picks the best variant as documented, floors a run with
  no effort, and takes each long run's limit from the run;
- bench.py passes the library's call counter switch through the solver shim;
- the installed Huub has the fix for the diffn bug of Huub 100.1.0;
- the study import ignores only what cannot move a result, maps the study's
  names to this experiment's, and the gaps are the rest.

The solver cross-check is crosscheck.py; `make check` runs both.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from common import bench as common_bench
from common import solvers
from common import study as common_study
from energy import analysis, bench, study, validate
from energy.instances import generate

HERE = Path(__file__).resolve().parent
ENERGY = HERE.parent
LIBS = ENERGY / "models" / "blackbox_libs.mzn"


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    """The blackbox with its unit test, built from source."""
    build = tmp_path_factory.mktemp("blackboxes")
    src = ENERGY / "blackboxes"
    subprocess.run(
        ["cmake", "-S", src, "-B", build, "-DENERGY_TESTS=ON", "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", build, "--parallel"], check=True, capture_output=True)
    return build


def test_propagator_against_enumeration(built):
    r = subprocess.run([built / "test_energy_bb"], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "unsound=0" in r.stdout or "OK" in r.stdout.splitlines()[-1], r.stdout


# ---------------------------------------------------------------------------
# The installed library
# ---------------------------------------------------------------------------


def _installed() -> ctypes.CDLL:
    if not LIBS.exists():
        pytest.skip("energy/models/blackbox_libs.mzn missing: run software/install.sh energy")
    m = re.search(r'energy_bb_lib = "([^"]+)"', LIBS.read_text())
    dll = ctypes.CDLL(m.group(1))
    dll.fzn_init.restype = ctypes.c_void_p
    dll.fzn_init.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t]
    dll.fzn_free.argtypes = [ctypes.c_void_p]
    i64p = ctypes.POINTER(ctypes.c_int64)
    f64p = ctypes.POINTER(ctypes.c_double)
    size = ctypes.c_size_t
    dll.fzn_blackbox.argtypes = [ctypes.c_void_p, i64p, size, f64p, size, i64p, size, f64p, size]
    return dll


def _call(energies: list[int], bounds: list[int], weak: bool = False) -> list[int]:
    dll = _installed()
    args = [str(len(energies)).encode(), ",".join(map(str, energies)).encode()]
    if weak:
        args.append(b"weak")
    handle = dll.fzn_init((ctypes.c_char_p * len(args))(*args), len(args))
    assert handle
    a = (ctypes.c_int64 * len(bounds))(*bounds)
    b = (ctypes.c_int64 * len(bounds))()
    dll.fzn_blackbox(handle, a, len(bounds), None, 0, b, len(bounds), None, 0)
    dll.fzn_free(handle)
    return list(b)


def _failed(out: list[int]) -> bool:
    """The library reports a failure as an empty interval on S_1."""
    return out[2] > out[3]


# Capacity at most 3, and two tasks of energy 6 and 7 that must both run
# inside [0, 4): 13 units of energy in 12. Each task alone, and the sum of
# lb(D) * lb(H), fit easily. Layout: [K, then S, C, D, H per task] as [lb, ub].
TASK = [0, 3, 1, 4, 1, 7, 1, 7]
OVERLOAD = [0, 3, *TASK, *TASK]


def test_installed_library_detects_an_overload_only_exact_energies_show():
    assert _failed(_call([6, 7], OVERLOAD))
    assert not _failed(_call([6, 7], OVERLOAD, weak=True))
    assert not _failed(_call([6, 6], OVERLOAD))


def test_installed_library_leaves_bounds_beyond_2_to_the_30_alone():
    bounds = [0, 1 << 40, 0, 5, 0, 9, 1, 6, 1, 6, 0, 5, 0, 9, 1, 4, 1, 4]
    assert _call([6, 4], bounds) == bounds


# ---------------------------------------------------------------------------
# Instances and the validator
# ---------------------------------------------------------------------------


def test_instances_regenerate():
    files = generate.instances()
    differ = [p.name for p, text in files.items() if not p.exists() or p.read_text() != text]
    assert differ == []
    committed = set(generate.HERE.glob("*.dzn")) | set((generate.HERE / "sched").glob("*.dzn"))
    assert committed == set(files)


def test_psplib_files_match_their_checksums():
    sums = (generate.PSPLIB / "SHA256SUMS").read_text().split("\n")
    pairs = [line.split() for line in sums if line.strip()]
    assert len(pairs) == 60
    for digest, name in pairs:
        assert hashlib.sha256((generate.PSPLIB / name).read_bytes()).hexdigest() == digest, name


def test_free_family_areas_are_yangs():
    # Yang, Schutt and Stuckey's free-5: areas i * (10 - i), i = 1..5.
    data = validate.load_instance(bench.data_file("free-5"))
    assert sorted(data["area"]) == [9, 16, 21, 24, 25]
    assert data["strip_width"] == 10


# free-5, optimum 11 (the area bound: 95 in a strip of width 10), as Gecode found it.
FREE5 = {
    "strip_height": 11,
    "x": [0, 5, 0, 8, 0],
    "y": [0, 0, 8, 0, 5],
    "width": [5, 3, 7, 2, 3],
    "height": [5, 8, 3, 8, 3],
}
# j3013_1-f2-k8, optimum 14.
SCHED = {
    "makespan": 14,
    "start": [0, 2, 2, 3, 10, 4, 4, 10],
    "duration": [2, 2, 1, 7, 4, 1, 6, 4],
    "height": [15, 10, 5, 3, 2, 1, 15, 16],
}


def _check(name: str, values: dict) -> str | None:
    return validate.validate({"data_file": str(bench.data_file(name))}, {"solution": values})


def test_validator_accepts_optimal_solutions():
    assert _check("free-5", FREE5 | {"objective": 11}) is None
    assert _check("j3013_1-f2-k8", SCHED | {"objective": 14}) is None


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"width": [5, 3, 7, 3, 3]}, "is not area"),
        ({"x": [0, 5, 0, 9, 0]}, "outside the strip"),
        ({"y": [0, 0, 8, 0, 4]}, "overlap"),
        ({"strip_height": 10}, "outside the strip"),
        ({"objective": 12}, "objective"),
        ({"x": [0, 5, 0, 8]}, "lengths"),
    ],
)
def test_validator_rejects_broken_packings(change, reason):
    found = _check("free-5", FREE5 | {"objective": 11} | change)
    assert found is not None and reason in found, found


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"height": [14, 10, 5, 3, 2, 1, 15, 16]}, "not allowed"),
        ({"start": [0, 2, 2, 3, 10, 4, 1, 10]}, "precedence 1 -> 7"),
        ({"makespan": 13}, "after the makespan"),
        ({"start": [0, 2, 2, 3, 4, 4, 4, 10]}, "overloaded at time 4"),
    ],
)
def test_validator_rejects_broken_schedules(change, reason):
    found = _check("j3013_1-f2-k8", SCHED | change)
    assert found is not None and reason in found, found


def test_run_sets_name_existing_instances_models_and_searches():
    for spec in bench.run_sets().values():
        for setting, rows in spec.cells.items():
            assert setting in bench.SETTINGS
            for name, model in rows:
                assert bench.data_file(name).exists(), name
                assert bench.model_file(name, model).exists(), (name, model)
    for searches in bench.SEARCHES.values():
        for file in searches.values():
            assert (bench.MODELS_DIR / file).exists(), file


def test_every_blackbox_model_is_its_baseline_plus_the_blackbox():
    for files in bench.MODELS.values():
        for key in [*bench.BLACKBOX, *bench.ABLATION]:
            base = key.split("-")[0]
            plain = (bench.MODELS_DIR / files[base]).read_text()
            bb = (bench.MODELS_DIR / files[key]).read_text()
            includes = set(re.findall(r'include "([^"]+)"', plain))
            assert includes < set(re.findall(r'include "([^"]+)"', bb)), key


# ---------------------------------------------------------------------------
# Analysis, import and gaps
# ---------------------------------------------------------------------------


def _runs(rows: list[tuple]) -> pd.DataFrame:
    cols = ["problem", "model_key", "configuration", "status", "objective", "solved", "time_s"]
    t = pd.DataFrame(rows, columns=cols)
    t["run_set"] = "main"
    t["valid"] = True
    t["invalid_reason"] = None
    t["outcome"] = t["solved"].map({True: "solved", False: "limit"})
    t["par2"] = t["time_s"].where(t["solved"], 120.0)
    return t


def test_analysis_flags_disagreeing_optima_and_solutions_below_them():
    t = _runs(
        [
            ("a", "table", "gecode-pos", "OPTIMAL_SOLUTION", 23, True, 1.0),
            ("a", "table-bb", "gecode-pos", "OPTIMAL_SOLUTION", 24, True, 1.0),
            ("b", "table", "gecode-pos", "OPTIMAL_SOLUTION", 60, True, 1.0),
            ("b", "table-bb", "chuffed-pos", "SATISFIED", 59, False, 60.0),
        ]
    )
    found, notes = analysis.problems(t)
    assert any("a: different optima" in f for f in found)
    assert any("objective 59 below the proved optimum 60" in f for f in found)
    assert notes == []


def test_analysis_lists_a_known_solver_bug_instead_of_failing(monkeypatch):
    bug = {("rand-n24-s2", "table", "huub-free"): "Huub 100.1.0 diffn bug"}
    monkeypatch.setattr(analysis, "KNOWN_INVALID", bug)
    t = _runs([("rand-n24-s2", "table", "huub-free", "OPTIMAL_SOLUTION", 21, False, 0.4)])
    t["valid"] = False
    t["outcome"] = "invalid"
    t["invalid_reason"] = "solution 8: rectangles 1 and 6 overlap"
    found, notes = analysis.problems(t)
    assert found == [] and len(notes) == 1
    t["configuration"] = "huub-pos"
    found, _ = analysis.problems(t)
    assert len(found) == 1


def test_huub_reports_the_diffn_reproduction_unsatisfiable():
    """software/huub carries upstream's fix 18dd4f4 (README, "A Huub bug")."""
    minizinc = shutil.which("minizinc")
    if minizinc is None:
        pytest.skip("minizinc is not on PATH: source ./env.sh")
    model = HERE / "huub-diffn.mzn"
    r = subprocess.run(
        [minizinc, "--solver", solvers.HUUB, model], capture_output=True, text=True, check=False
    )
    assert "=====UNSATISFIABLE=====" in r.stdout, r.stdout + r.stderr


def test_analysis_picks_the_variant_that_solves_most_then_lowest_par2():
    t = _runs(
        [
            ("a", "table", "chuffed-pos", "OPTIMAL_SOLUTION", 1, True, 9.0),
            ("b", "table", "chuffed-pos", "SATISFIED", 1, False, 60.0),
            ("a", "altvars", "chuffed-free", "OPTIMAL_SOLUTION", 1, True, 2.0),
            ("b", "altvars", "chuffed-free", "SATISFIED", 1, False, 60.0),
            ("a", "table", "chuffed-free", "OPTIMAL_SOLUTION", 1, True, 40.0),
            ("b", "table", "chuffed-free", "OPTIMAL_SOLUTION", 1, True, 40.0),
            ("a", "table-bbweak", "chuffed-free", "OPTIMAL_SOLUTION", 1, True, 0.1),
            ("b", "table-bbweak", "chuffed-free", "OPTIMAL_SOLUTION", 1, True, 0.1),
        ]
    )
    assert analysis.best_variant(t, bench.PLAIN) == ("table", "chuffed-free")
    rest = t[t["configuration"] != "chuffed-free"]
    assert analysis.best_variant(rest, bench.PLAIN) == ("table", "chuffed-pos")
    assert analysis.best_variant(t, bench.BLACKBOX) is None


def test_best_known_prefers_a_proved_optimum_and_ignores_invalid_runs():
    t = _runs(
        [
            ("a", "table", "gecode-pos", "OPTIMAL_SOLUTION", 23, True, 1.0),
            ("b", "table", "gecode-pos", "SATISFIED", 70, False, 60.0),
            ("b", "table-bb", "gecode-pos", "SATISFIED", 68, False, 60.0),
            ("b", "table", "huub-free", "SATISFIED", 60, False, 60.0),
        ]
    )
    t.loc[3, "valid"] = False
    assert analysis.best_known(t) == {"a": 23, "b": 68}


def test_ratios_and_rates_floor_a_run_with_no_effort():
    """CP-SAT proves some instances at the root with 0 failures (common.metrics floors)."""
    t = _runs(
        [
            ("a", "table", "cpsat-free", "OPTIMAL_SOLUTION", 9, True, 4.0),
            ("a", "table-bb", "cpsat-free", "OPTIMAL_SOLUTION", 9, True, 2.0),
        ]
    )
    t["effort"] = [500, 0]
    t["best_found"] = True
    a, b = t.iloc[[0]], t.iloc[[1]]
    assert analysis.compare(a, b) == {
        "both_solved": 1,
        "speedup": pytest.approx(2.0),
        "effort_ratio": pytest.approx(500.0),
    }
    assert analysis.variant_stats(b)["rate"] == pytest.approx(0.5)


def test_long_takes_each_limit_from_its_run():
    t = _runs(
        [
            ("free-12", "table", "gecode-pos", "SATISFIED", 70, False, 400.0),
            ("free-12", "table-bb", "gecode-pos", "OPTIMAL_SOLUTION", 60, True, 30.0),
        ]
    )
    t["run_set"] = ["long", "main"]
    t["limit_s"] = [400, 45]
    row = analysis.long(t).set_index(["configuration", "problem"]).loc[("gecode-pos", "free-12")]
    assert (row["table_limit_s"], row["table-bb_limit_s"]) == (400, 45)


def test_bench_sets_the_call_counter_in_the_solver_shim(tmp_path, monkeypatch):
    monkeypatch.delenv("ENERGY_BB_STATS", raising=False)
    try:
        bench.configuration("chuffed-free", "pack", tmp_path)
    except (LookupError, FileNotFoundError) as e:
        pytest.skip(f"pinned solvers missing: {e}")
    assert "ENERGY_BB_STATS=1 " in (tmp_path / "solvers" / "chuffed-free.sh").read_text()
    assert "ENERGY_BB_STATS" not in os.environ


def test_bb_calls_reads_the_library_counter():
    tail = "x\nenergy_bb calls=101 rounds=101 windows=1752 tight=970\n"
    assert analysis.bb_calls(tail) == {"bb_calls": 101}
    assert analysis.bb_calls(None) == {"bb_calls": None}


def test_study_import_ignores_only_comments_layout_and_the_library_path(tmp_path):
    theirs, mine = tmp_path / "theirs.mzn", tmp_path / "mine.mzn"
    theirs.write_text(
        '% old comment\ninclude "energy-bb.mzn";\n'
        "predicate energy_resource(list of var int: vs) :: blackbox_dll(\n"
        '    "../blackbox/lib/energy_bb",\n    energy_blackbox_args(),\n);\n'
    )
    mine.write_text(
        'include "energy-bb.mzn";\n% new comment\ninclude "blackbox_libs.mzn";\n'
        "predicate energy_resource(list of var int: vs) :: blackbox_dll(\n"
        "    energy_bb_lib,\n    energy_blackbox_args(),\n);\n"
    )
    assert common_study.model_text(theirs) == common_study.model_text(mine)
    mine.write_text(
        mine.read_text().replace("energy_blackbox_args()", 'energy_blackbox_args() ++ ["weak"]')
    )
    assert common_study.model_text(theirs) != common_study.model_text(mine)


def test_study_library_has_the_recorded_source_digest():
    lib = common_study.DEFAULT_SOURCE / study.STUDY_DIR / "blackbox" / "lib"
    libs = sorted(lib.glob("*energy_bb*")) if lib.exists() else []
    if not libs:
        pytest.skip(f"no study library under {lib}")
    assert study.check_library(libs[0]) == []


def _record(solver: str, config: str, search: str, model: str, flags: list[str]) -> dict:
    command = ["--solver", f"{solver}.msc", "-t", "60000", *flags, f"models/{model}.mzn"]
    return {
        "id": f"free-9/{config}",
        "instance": "free-9",
        "solver": solver,
        "config": config,
        "search": search,
        "labels": {"model": model},
        "identity": {"time_limit_s": 60.0, "command": command},
    }


@pytest.mark.parametrize(
    "solver, config, search, model, flags, expected",
    [
        ("gecode", "g-pos-bb", "positions", "pack-table-bb", [], ("table-bb", "gecode-pos")),
        (
            "gecode",
            "g-rst-table",
            "wdeg",
            "pack-table",
            ["--restart", "luby"],
            ("table", "gecode-wdeg"),
        ),
        (
            "gecode",
            "g-shp-altopt-bb",
            "shapes",
            "pack-altopt-shape-bb",
            [],
            ("altopt-bb", "gecode-shapes"),
        ),
        (
            "chuffed",
            "c-free-altvars",
            "positions",
            "pack-altvars-shape",
            ["-f"],
            ("altvars", "chuffed-free"),
        ),
        ("chuffed", "c-pos-table", "positions", "pack-table", [], ("table", "chuffed-pos")),
        ("huub", "def-bb", "positions", "pack-table-bb", [], ("table-bb", "huub-pos")),
        ("cpsat", "free-table", "sched-starts", "sched-table", ["-f"], ("table", "cpsat-free")),
    ],
)
def test_study_names_map_to_this_experiment(solver, config, search, model, flags, expected):
    r = _record(solver, config, search, model, flags)
    assert (study.model_key(r), study.configuration(r)) == expected
    assert study.limit(r) == 60


def test_gaps_are_the_grid_without_the_imported_runs():
    sets = bench.run_sets()
    done = {("free-9", "table", "huub-pos", 60), ("free-9", "table", "huub-pos", 300)}
    gaps = common_bench.gaps(sets, done)
    main = gaps["main"].cells
    assert ("free-9", "table") not in main["huub-pos"]
    assert ("free-10", "table") in main["huub-pos"]
    total = sum(len(rows) for spec in sets.values() for rows in spec.cells.values())
    left = sum(len(rows) for spec in gaps.values() for rows in spec.cells.values())
    assert total - left == 1


def test_restrict_keeps_the_cells_of_some_configurations_and_one_family():
    sets = bench.run_sets()
    out = bench.restrict(sets, ["huub-pos", "huub-free"], "pack")
    assert set(out) == {"main", "long"}
    assert set(out["main"].cells) == {"huub-pos", "huub-free"}
    assert len(out["main"].cells["huub-pos"]) == 11 * 2
    assert all(bench.family(i) == "pack" for rows in out["main"].cells.values() for i, _ in rows)
    assert out["long"].cells == {"huub-free": [c for c in bench.LONG["huub-free"]]}
    assert out["long"].timeout_s == 300
    assert bench.restrict(sets, None, None) == sets
    assert bench.restrict(sets, ["gecode-shapes"], "sched").keys() == {"main"}


# ---------------------------------------------------------------------------
# The final grid
# ---------------------------------------------------------------------------


def test_final_grid_runs_every_cell_at_300_s_in_a_run_set_the_analysis_reads():
    sets = bench.final_run_sets()
    assert set(sets) == {"main"}
    assert all(spec.timeout_s == 300 for spec in sets.values())


def test_final_grid_runs_exactly_the_locked_models_and_the_ablation():
    cells = bench.final_run_sets()["main"].cells
    assert set(cells) == set(bench.FINAL_MODELS)
    instances = {f: bench.MAIN_INSTANCES[f] for f in bench.FAMILIES}
    for setting, rows in cells.items():
        for fam in bench.FAMILIES:
            plain, bb = bench.FINAL_MODELS[setting][fam]
            assert plain in bench.PLAIN and bb in bench.BLACKBOX
            keys = [plain, bb, *bench.FINAL_ABLATIONS.get(setting, [])]
            got = [(i, m) for i, m in rows if bench.family(i) == fam]
            assert sorted(got) == sorted((i, m) for i in instances[fam] for m in keys)
    assert set(bench.FINAL_ABLATIONS) <= set(bench.FINAL_MODELS)
    assert all("table-bbweak" in keys for keys in bench.FINAL_ABLATIONS.values())


def test_final_grid_names_existing_models_and_settings():
    for setting, by_family in bench.FINAL_MODELS.items():
        assert setting in bench.SETTINGS
        assert set(by_family) == set(bench.FAMILIES)
        for fam, keys in by_family.items():
            for key in [*keys, *bench.FINAL_ABLATIONS.get(setting, [])]:
                assert key in bench.MODELS[fam], (setting, fam, key)
                assert (bench.MODELS_DIR / bench.MODELS[fam][key]).exists()


def test_final_grid_leaves_the_preliminary_grid_alone():
    sets = bench.run_sets()
    assert set(sets) == {"main", "long", "highs"}
    assert (sets["main"].timeout_s, sets["long"].timeout_s) == (60, 300)


def test_highs_final_grid_runs_the_locked_highs_models_at_300_s():
    sets = bench.final_highs_run_sets()
    assert list(sets) == ["highs"]  # the run set highs-blackbox/extract.py reads
    spec = sets["highs"]
    assert spec.timeout_s == bench.FINAL_LIMIT_S == 300
    every = [i for f in bench.FAMILIES for i in bench.MAIN_INSTANCES[f]]
    assert set(bench.HIGHS_FINAL_INSTANCES) <= set(every)
    assert len(set(bench.HIGHS_FINAL_INSTANCES)) == len(bench.HIGHS_FINAL_INSTANCES)
    assert {bench.family(i) for i in bench.HIGHS_FINAL_INSTANCES} == set(bench.FAMILIES)
    expected: dict[str, list[tuple[str, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert key in bench.HIGHS_CELLS[setting]
        expected.setdefault(setting, []).extend((i, key) for i in bench.HIGHS_FINAL_INSTANCES)
    assert spec.cells == expected
    [(s1, plain), (s2, blackbox), (s3, ablated)] = bench.HIGHS_FINAL
    assert (s1, s2, s3) == ("highs", "highs", "highs-noreason")
    assert plain in bench.PLAIN and blackbox in bench.BLACKBOX and ablated == blackbox
    assert sum(len(rows) for rows in spec.cells.values()) <= 36
    # The main grid leaves HiGHS out.
    for spec in bench.final_run_sets().values():
        assert not any(s.startswith("highs") for s in spec.cells)


def test_long_is_empty_without_a_long_run_set():
    t = _runs([("free-12", "table", "gecode-pos", "OPTIMAL_SOLUTION", 60, True, 30.0)])
    t["run_set"] = ["main"]
    t["limit_s"] = [300]
    assert analysis.long(t).empty
