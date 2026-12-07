"""Fast checks for the square-packing experiment: no search.

- the C++ brute-force test of the library (tests/test_core.cpp): the orders,
  the order propagator, and the 2D and strip wasted-space tests against
  brute force on small boards;
- the installed library, the one the models load, prunes what each mode
  should and refuses bad arguments;
- the instances regenerate to the committed files, and brute.py reproduces
  the known answers of the small ones;
- the validator accepts a real packing and rejects broken ones;
- the run sets name existing instances and models, and each blackbox model
  is the model it extends plus the blackbox;
- the final grid runs at 300 s, with exactly the locked plain and blackbox
  models per configuration and family, on each solver's own instances;
- the analysis checks answers against known.json, compares variants only on
  shared instances, picks the best variant as documented, and takes each
  long run's limit from the run;
- the study import ignores only what cannot move a result, maps the study's
  names to this experiment's, and the gaps are the rest.

The solver cross-check is crosscheck.py; `make check` runs both.
"""

from __future__ import annotations

import ctypes
import re
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from common import bench as common_bench
from common import study as common_study
from packing import analysis, bench, brute, study, validate
from packing.instances import generate

HERE = Path(__file__).resolve().parent
PACKING = HERE.parent
LIBS = PACKING / "models" / "blackbox_libs.mzn"


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    """The library with its unit test, built from source."""
    build = tmp_path_factory.mktemp("blackboxes")
    src = PACKING / "blackboxes"
    subprocess.run(
        ["cmake", "-S", src, "-B", build, "-DPACKING_TESTS=ON", "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", build, "--parallel"], check=True, capture_output=True)
    return build


def test_library_against_brute_force(built):
    r = subprocess.run([built / "test_packing_core"], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1].endswith(" checks, 0 failures"), r.stdout


# ---------------------------------------------------------------------------
# The installed library
# ---------------------------------------------------------------------------


def _installed() -> ctypes.CDLL:
    if not LIBS.exists():
        pytest.skip("packing/models/blackbox_libs.mzn missing: run software/install.sh packing")
    m = re.search(r'packing_bb_lib = "([^"]+)"', LIBS.read_text())
    dll = ctypes.CDLL(m.group(1))
    dll.fzn_init.restype = ctypes.c_void_p
    dll.fzn_init.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t]
    dll.fzn_free.argtypes = [ctypes.c_void_p]
    i64p = ctypes.POINTER(ctypes.c_int64)
    f64p = ctypes.POINTER(ctypes.c_double)
    size = ctypes.c_size_t
    dll.fzn_blackbox.argtypes = [ctypes.c_void_p, i64p, size, f64p, size, i64p, size, f64p, size]
    return dll


def _call(args: list[str], bounds: list[int]) -> list[int] | None:
    """The library's output bounds, or None if it refuses the arguments."""
    dll = _installed()
    encoded = [a.encode() for a in args]
    handle = dll.fzn_init((ctypes.c_char_p * len(encoded))(*encoded), len(encoded))
    if not handle:
        return None
    a = (ctypes.c_int64 * len(bounds))(*bounds)
    b = (ctypes.c_int64 * len(bounds))()
    dll.fzn_blackbox(handle, a, len(bounds), None, 0, b, len(bounds), None, 0)
    dll.fzn_free(handle)
    return list(b)


# Two 3 x 3 squares in a 5 x 5 rectangle, x fixed at 0 and 2, y free. Column
# 2 would hold both, 6 cells in a column of 5. Layout: [x1, x2, y1, y2, side]
# as [lb, ub].
OVERLAP_IN_X = [0, 0, 2, 2, 0, 2, 0, 2, 5, 5]


def test_installed_strip_bound_fails_where_the_2d_bound_sees_nothing():
    strip = _call(["strip", "5", "5", "3,3"], OVERLAP_IN_X)
    assert strip[8] > strip[9]  # failure: an empty interval on side
    assert _call(["waste", "5", "5", "3,3"], OVERLAP_IN_X) == OVERLAP_IN_X


def test_installed_strip_bound_raises_the_side_to_the_area_bound():
    # Squares 2 and 1 need area 5, so side 2 cannot work.
    out = _call(["strip", "3", "3", "2,1"], [0, 1, 0, 2, 0, 1, 0, 2, 2, 3])
    assert out[8:] == [3, 3]


def test_installed_order_propagator_moves_to_the_next_free_cell():
    # Two 2 x 2 squares on a 4 x 4 board, the first at the origin. In
    # column-major order the second fits first at (0, 2), cell 2, and last
    # at (2, 2), cell 10. Layout: [position1, position2, x1, x2, y1, y2, side].
    bounds = [0, 0, 0, 15, 0, 0, 0, 2, 0, 0, 0, 2, 4, 4]
    assert _call(["colmajor", "4", "4", "2,2"], bounds)[2:4] == [2, 10]


def test_installed_library_refuses_bad_arguments_and_ignores_wrong_sizes():
    assert _call(["strip", "4", "4", "5"], [0, 0, 0, 0, 4, 4]) is None
    assert _call(["corner", "4", "4", "2"], [0, 0, 0, 0, 4, 4]) is None
    # Three variables expected (x, y, side), two given: bounds pass through.
    assert _call(["strip", "4", "4", "2"], [0, 9, 0, 9]) == [0, 9, 0, 9]


# ---------------------------------------------------------------------------
# Instances, brute force and the validator
# ---------------------------------------------------------------------------


def test_instances_regenerate():
    files = generate.instances()
    differ = [p.name for p, text in files.items() if not p.exists() or p.read_text() != text]
    assert differ == []
    committed = set(generate.HERE.glob("*.dzn")) | {generate.HERE / "known.json"}
    assert committed == set(files)


def test_known_answers_are_a005842_and_the_partridge_post():
    known = validate.known()
    assert [known[f"sq-n{n}"]["optimum"] for n in (18, 20, 22, 24)] == [47, 54, 62, 71]
    assert known["partridge-n8"] == {"optimum": 36, "proved": True}
    assert known["rect-n20-85x34"] == {"feasible": True}
    assert known["rect-n20-76x38"] == {"feasible": False}


@pytest.mark.parametrize("n", range(2, 9))
def test_brute_force_reproduces_a005842(n):
    assert brute.optimum(list(range(n, 0, -1))) == validate.known()[f"sq-n{n}"]["optimum"]


def test_brute_force_reproduces_the_small_answers():
    for n in (2, 3):
        data = validate.load_instance(bench.data_file(f"partridge-n{n}"))
        assert brute.optimum(data["size"]) == validate.known()[f"partridge-n{n}"]["optimum"]
    for name, entry in validate.known().items():
        data = validate.load_instance(bench.data_file(name))
        if "feasible" in entry and data["n_squares"] <= 8:
            fits = brute.fits(data["size"], data["board_width"], data["board_height"])
            assert fits == entry["feasible"], name


# sq-n6, optimum 11, as Gecode found it with so-split-strip.
SQ6 = {"side": 11, "x": [0, 0, 7, 8, 5, 5], "y": [0, 6, 0, 4, 6, 8]}


def _check(name: str, values: dict) -> str | None:
    return validate.validate(
        {"problem": name, "data_file": str(bench.data_file(name))}, {"solution": values}
    )


def test_validator_accepts_an_optimal_packing():
    assert _check("sq-n6", SQ6 | {"objective": 11}) is None


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"x": [0, 0, 8, 8, 5, 5]}, "leaves the 11 x 11 board"),
        ({"y": [0, 6, 0, 4, 6, 7]}, "overlaps"),
        ({"side": 10}, "below the known optimum 11"),
        ({"objective": 12}, "objective"),
        ({"x": [0, 0, 7, 8, 5]}, "wrong length"),
        ({"side": None}, "malformed"),
    ],
)
def test_validator_rejects_broken_packings(change, reason):
    found = _check("sq-n6", SQ6 | {"objective": 11} | change)
    assert found is not None and reason in found, found


def test_validator_rejects_any_packing_of_an_infeasible_rectangle():
    found = _check("rect-n7-13x11", {"side": 13, "x": [0] * 7, "y": [0] * 7})
    assert found is not None and "known to be infeasible" in found


def test_validator_checks_unknown_instances_on_geometry_alone():
    # A side above the board: the board limits, and the side is only an upper bound.
    data = {
        "problem": "SmallestSquare",
        "n_squares": 2,
        "size": [2, 1],
        "board_width": 3,
        "board_height": 3,
    }
    assert validate.check(data, {"side": 3, "x": [0, 2], "y": [0, 0]}) is None
    found = validate.check(data, {"side": 2, "x": [0, 2], "y": [0, 0]})
    assert "leaves the 2 x 2 board" in found


# ---------------------------------------------------------------------------
# Run sets and models
# ---------------------------------------------------------------------------


def test_run_sets_name_existing_instances_and_models():
    for spec in [*bench.run_sets().values(), *bench.final_run_sets().values()]:
        for setting, rows in spec.cells.items():
            assert setting in bench.SETTINGS
            for name, model in rows:
                assert bench.data_file(name).exists(), name
                assert bench.model_file(model).exists(), model
                assert name in validate.known(), name
    for search in bench.FAMILY_SEARCH.values():
        assert (bench.MODELS_DIR / f"search-{search}.mzn").exists()


def _includes(key: str) -> set[str]:
    """The model files a model includes, directly or not."""
    seen: set[str] = set()
    todo = [f"{key}.mzn"]
    while todo:
        name = todo.pop()
        if name in seen or not (bench.MODELS_DIR / name).exists():
            continue
        seen.add(name)
        todo += re.findall(r'include "([^"]+)"', (bench.MODELS_DIR / name).read_text())
    return seen


def test_every_blackbox_model_is_the_model_it_extends_plus_a_blackbox():
    # The order models replace the base model's disjunctive or shell channel
    # with the blackbox and keep the rest, including the search.
    for key, (base, _) in bench.BLACKBOX.items():
        assert _includes(base) - {f"{base}.mzn"} <= _includes(key), key
        extra = _includes(key) - _includes(base)
        assert extra & {"packing-waste-bb.mzn", "packing-order-bb.mzn"}, key


def test_every_plain_model_is_free_of_blackboxes():
    for key in bench.PLAIN:
        assert "blackbox_libs.mzn" not in _includes(key), key


def test_long_pairs_extend_the_main_run_set_with_the_same_configurations():
    for config, rows in bench.LONG.items():
        assert config in bench.MAIN
        for name, model in rows:
            if bench.family(name) != "partridge":
                assert (name, model) in bench.MAIN[config], (config, name, model)


def test_final_grid_runs_every_cell_at_300_s_as_run_set_main():
    sets = bench.final_run_sets()
    assert list(sets) == ["main"]  # the name analysis.py reads
    assert {spec.timeout_s for spec in sets.values()} == {300}


def test_highs_final_grid_runs_the_locked_highs_models_at_300_s():
    sets = bench.final_highs_run_sets()
    assert list(sets) == ["highs"]  # the run set highs-blackbox/extract.py reads
    spec = sets["highs"]
    assert spec.timeout_s == bench.FINAL_TIMEOUT_S == 300
    assert set(bench.HIGHS_FINAL_INSTANCES) <= set(bench.HIGHS_INSTANCES)
    assert len(set(bench.HIGHS_FINAL_INSTANCES)) == len(bench.HIGHS_FINAL_INSTANCES)
    assert {bench.family(i) for i in bench.HIGHS_FINAL_INSTANCES} == set(bench.FAMILIES)
    expected: dict[str, list[tuple[str, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert setting == "highs" and (key in bench.PLAIN or key in bench.BLACKBOX)
        expected.setdefault(setting, []).extend((i, key) for i in bench.HIGHS_FINAL_INSTANCES)
    assert spec.cells == expected
    [(_, plain), (_, blackbox)] = bench.HIGHS_FINAL
    assert plain in bench.PLAIN and blackbox in bench.BLACKBOX
    assert sum(len(rows) for rows in spec.cells.values()) <= 30
    # The main grid leaves HiGHS out.
    for spec in bench.final_run_sets().values():
        assert not any(s.startswith("highs") for s in spec.cells)


def test_final_grid_runs_exactly_the_locked_pair_per_configuration_and_family():
    cells = bench.final_run_sets()["main"].cells
    assert set(cells) == set(bench.SETTINGS) - set(bench.HIGHS_CELLS) == set(bench.FINAL_MODELS)
    for config, rows in cells.items():
        assert len(rows) == len(set(rows)), config
        for fam in bench.FAMILIES:
            got = {(i, m) for i, m in rows if bench.family(i) == fam}
            if fam not in bench.FINAL_MODELS[config]:
                assert got == set(), (config, fam)
                continue
            expected = bench.FINAL_INSTANCES[config][fam]
            assert {i for i, _ in got} == set(expected), (config, fam)
            assert all(bench.family(i) == fam for i in expected), (config, fam)
            assert got == set(bench.cross(expected, list(bench.FINAL_MODELS[config][fam])))


def test_final_locked_keys_are_a_plain_model_and_its_blackbox():
    for config, fams in bench.FINAL_MODELS.items():
        for fam, (plain, bb) in fams.items():
            assert plain in bench.PLAIN and bench.model_file(plain).exists(), (config, fam)
            assert bb in bench.BLACKBOX and bench.model_file(bb).exists(), (config, fam)
            assert bench.BLACKBOX[bb][0] == plain, (config, fam)


def test_final_grid_keeps_each_solvers_instances_and_the_partridge_family():
    cells = bench.final_run_sets()["main"].cells
    for config, rows in cells.items():
        ran = {i for i, _ in bench.MAIN[config]}
        assert {i for i, _ in rows} <= ran, config
    for config in ("gecode", "chuffed", "chuffed-free"):
        assert {i for i, _ in cells[config] if bench.family(i) == "partridge"} == set(
            bench.PARTRIDGE
        )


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
    t["family"] = t["problem"].map(bench.family)
    t["solver_name"] = t["configuration"].str.split("-").str[0]
    t["par2"] = t["time_s"].where(t["solved"], 120.0)
    t["best_found"] = t["solved"]
    t["effort"] = 1000
    return t


def test_analysis_checks_optima_and_answers_against_known_json():
    t = _runs(
        [
            ("sq-n18", "so-split", "gecode", "OPTIMAL_SOLUTION", 48, True, 1.0),
            ("sq-n20", "so-split", "gecode", "OPTIMAL_SOLUTION", 54, True, 1.0),
            ("sq-n20", "so-split-strip", "gecode", "OPTIMAL_SOLUTION", 55, True, 1.0),
            ("sq-n22", "so-split", "chuffed", "SATISFIED", 61, False, 60.0),
            ("sq-n22", "so-split-strip", "chuffed", "OPTIMAL_SOLUTION", 62, True, 9.0),
            ("rect-n20-85x34", "so-split", "gecode", "UNSATISFIABLE", None, True, 9.0),
            ("rect-n20-76x38", "so-split", "gecode", "OPTIMAL_SOLUTION", 76, True, 9.0),
            ("rect-n20-76x38", "so-split-strip", "gecode", "UNSATISFIABLE", None, True, 9.0),
        ]
    )
    found, notes = analysis.problems(t)
    assert notes == []
    assert any("sq-n18: proved optimum 48, known optimum 47" in f for f in found)
    assert any("sq-n20: different optima" in f for f in found)
    assert any("side 61 below the proved optimum 62" in f for f in found)
    assert any("rect-n20-85x34/so-split/gecode: reports a feasible" in f for f in found)
    assert any("rect-n20-76x38/so-split/gecode: reports a packing" in f for f in found)
    assert len(found) == 5


def test_analysis_fails_on_invalid_runs_without_a_known_bug():
    t = _runs([("sq-n20", "so-split", "huub", "SATISFIED", 60, False, 60.0)])
    t["valid"] = False
    t["outcome"] = "invalid"
    t["invalid_reason"] = "solution 3: square 4 overlaps another at cell (1, 2)"
    found, notes = analysis.problems(t)
    assert len(found) == 1 and notes == []


def test_analysis_picks_most_solved_then_lowest_par2():
    t = _runs(
        [
            ("sq-n20", "so-split", "chuffed", "OPTIMAL_SOLUTION", 54, True, 9.0),
            ("sq-n22", "so-split", "chuffed", "SATISFIED", 63, False, 60.0),
            ("sq-n20", "so-split", "chuffed-free", "OPTIMAL_SOLUTION", 54, True, 30.0),
            ("sq-n22", "so-split", "chuffed-free", "SATISFIED", 62, False, 60.0),
            ("sq-n20", "so-split-strip", "chuffed", "OPTIMAL_SOLUTION", 54, True, 0.1),
            ("sq-n22", "so-split-strip", "chuffed", "OPTIMAL_SOLUTION", 62, True, 0.1),
        ]
    )
    # Ending on the best side more often does not break a tie in solved runs
    # (common.metrics.best_variant): the lower PAR2 does.
    t.loc[3, "best_found"] = True
    assert analysis.best_variant(t, bench.PLAIN) == ("so-split", "chuffed")
    t.loc[0, "time_s"] = t.loc[0, "par2"] = 31.0
    assert analysis.best_variant(t, bench.PLAIN) == ("so-split", "chuffed-free")
    assert analysis.best_variant(t, list(bench.BLACKBOX)) == ("so-split-strip", "chuffed")


def test_analysis_compares_variants_only_on_the_instances_so_split_ran():
    t = _runs(
        [
            ("sq-n13", "lb-disj", "gecode", "OPTIMAL_SOLUTION", 30, True, 1.0),
            ("sq-n13", "bb-colmajor", "gecode", "OPTIMAL_SOLUTION", 30, True, 1.0),
            ("sq-n18", "lb-disj", "gecode", "SATISFIED", 48, False, 60.0),
            ("sq-n18", "bb-colmajor", "gecode", "SATISFIED", 48, False, 60.0),
            ("sq-n18", "so-split", "gecode", "OPTIMAL_SOLUTION", 47, True, 2.0),
            ("sq-n18", "so-split-strip", "gecode", "OPTIMAL_SOLUTION", 47, True, 1.0),
            ("sq-n19", "so-split", "gecode", "OPTIMAL_SOLUTION", 50, True, 2.0),
            ("sq-n19", "so-split-strip", "gecode", "OPTIMAL_SOLUTION", 50, True, 1.0),
        ]
    )
    runs = analysis.common_runs(t)
    assert set(runs["problem"]) == {"sq-n18", "sq-n19"}
    assert set(runs["model_key"]) == {"so-split", "so-split-strip"}
    s = analysis.summary(t)
    assert list(s["plain"]) == ["so-split/gecode"] and list(s["instances"]) == [2]
    p = analysis.pairs(t)
    order = p[p["model"] == "bb-colmajor"].iloc[0]
    assert (order["base"], order["bb_instances"]) == ("lb-disj", 2)
    assert p[p["model"] == "so-split-strip"].iloc[0]["speedup"] == pytest.approx(2.0)


def test_summary_compares_partridge_variants_without_so_split():
    t = _runs(
        [
            ("partridge-n8", "cheb-shell", "gecode", "SATISFIED", 37, False, 300.0),
            ("partridge-n9", "cheb-shell", "gecode", "SATISFIED", 47, False, 300.0),
            ("partridge-n8", "bb-chebyshev", "gecode", "SATISFIED", 37, False, 300.0),
            ("partridge-n9", "bb-chebyshev", "gecode", "SATISFIED", 46, False, 300.0),
        ]
    )
    s = analysis.summary(t)
    assert list(s["plain"]) == ["cheb-shell/gecode"]
    assert list(s["blackbox"]) == ["bb-chebyshev/gecode"]
    assert list(s["instances"]) == [2]


def test_long_takes_each_limit_from_its_run():
    t = _runs(
        [
            ("rect-n20-78x37", "so-split", "gecode", "SATISFIED", None, False, 400.0),
            ("rect-n20-78x37", "so-split-strip", "gecode", "OPTIMAL_SOLUTION", 78, True, 30.0),
        ]
    )
    t["run_set"] = ["long", "main"]
    t["limit_s"] = [400, 45]
    rows = analysis.long(t).set_index(["configuration", "problem"])
    row = rows.loc[("gecode", "rect-n20-78x37")]
    assert (row["so-split_limit_s"], row["so-split-strip_limit_s"]) == (400, 45)


def test_long_is_empty_without_a_long_run_set():
    t = _runs([("rect-n20-78x37", "so-split", "gecode", "SATISFIED", None, False, 600.0)])
    t["limit_s"] = 300
    assert analysis.long(t).empty


def test_best_known_prefers_a_proved_optimum_and_ignores_invalid_runs():
    t = _runs(
        [
            ("partridge-n8", "so-split", "gecode", "OPTIMAL_SOLUTION", 36, True, 1.0),
            ("partridge-n9", "cheb-shell", "gecode", "SATISFIED", 47, False, 60.0),
            ("partridge-n9", "bb-chebyshev", "gecode", "SATISFIED", 46, False, 60.0),
            ("partridge-n9", "so-split", "huub", "SATISFIED", 45, False, 60.0),
        ]
    )
    t.loc[3, "valid"] = False
    assert analysis.best_known(t) == {"partridge-n8": 36, "partridge-n9": 46}


def test_study_import_ignores_only_comments_layout_and_the_library_path(tmp_path):
    theirs, mine = tmp_path / "theirs.mzn", tmp_path / "mine.mzn"
    theirs.write_text(
        '% old comment\ninclude "so-split.mzn";\ninclude "packing-waste-bb.mzn";\n'
        "predicate strip_bounds(list of var int: vs) :: blackbox_dll(\n"
        '    "../blackbox/lib/packing_bb",\n    waste_args("strip")\n);\n'
    )
    mine.write_text(
        '% new comment\ninclude "packing-waste-bb.mzn";\ninclude "blackbox_libs.mzn";\n'
        'include "so-split.mzn";\n'
        "predicate strip_bounds(list of var int: vs) :: blackbox_dll(\n"
        '    packing_bb_lib,\n    waste_args("strip"),\n);\n'
    )
    assert common_study.model_text(theirs) == common_study.model_text(mine)
    mine.write_text(mine.read_text().replace('waste_args("strip")', 'waste_args("waste")'))
    assert common_study.model_text(theirs) != common_study.model_text(mine)


def test_study_library_has_the_recorded_source_digests():
    lib = common_study.DEFAULT_SOURCE / study.STUDY_DIR / "blackbox" / "lib"
    libs = sorted(lib.glob("*packing_bb*")) if lib.exists() else []
    if not libs:
        pytest.skip(f"no study library under {lib}")
    assert study.check_library(libs[0]) == []


def _record(solver: str, model: str, flags: list[str]) -> dict:
    command = ["--solver", f"{solver}.msc", "-t", "60000", *flags, f"models/{model}.mzn"]
    return {
        "id": f"sq-n20/{solver}/{model}/up",
        "instance": "sq-n20",
        "solver": solver,
        "config": model,
        "search": "up",
        "identity": {"time_limit_s": 300.0, "command": command},
    }


@pytest.mark.parametrize(
    "solver, model, flags, expected",
    [
        ("gecode", "bb-colmajor-waste", [], ("bb-colmajor-waste", "gecode")),
        ("chuffed", "so-split", [], ("so-split", "chuffed")),
        ("chuffed", "so-split-strip", ["-f"], ("so-split-strip", "chuffed-free")),
        ("huub", "so-split", ["-f"], ("so-split", "huub-free")),
        ("cpsat", "so-split-strip", [], ("so-split-strip", "cpsat")),
    ],
)
def test_study_names_map_to_this_experiment(solver, model, flags, expected):
    r = _record(solver, model, flags)
    assert (study.model_key(r), study.configuration(r)) == expected
    assert study.limit(r) == 300


def test_study_import_rejects_a_search_bench_py_does_not_use(tmp_path):
    r = _record("gecode", "so-split", []) | {"search": "down"}
    r["identity"]["digests"] = {}
    found = study.check([r], tmp_path)
    assert any("search down, bench.py uses up" in f for f in found)


def test_gaps_are_the_grid_without_the_imported_runs():
    sets = bench.run_sets()
    done = {("sq-n20", "so-split", "huub", 60), ("sq-n20", "so-split", "huub", 300)}
    gaps = common_bench.gaps(sets, done)
    main = gaps["main"].cells
    assert ("sq-n20", "so-split") not in main["huub"]
    assert ("sq-n22", "so-split") in main["huub"]
    total = sum(len(rows) for spec in sets.values() for rows in spec.cells.values())
    left = sum(len(rows) for spec in gaps.values() for rows in spec.cells.values())
    assert total - left == 1
