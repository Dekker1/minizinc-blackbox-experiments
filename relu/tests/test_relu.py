"""Fast checks for the ReLU network experiment: no search, about 30 s in total.

- the C++ unit test of the propagators (tests/test_nn.cpp) on every network:
  the forward pass against the training code, neuron removal, and every
  changed bound re-derived from its explanation and checked by enumeration;
- the validator's forward pass against the training code's exact outputs;
- the installed library, the one the models load, computes the network in
  value mode, and in bounds mode never removes a point of a small box;
- the cross-check instances regenerate to the committed files;
- the dynamic program agrees with exhaustive enumeration on a 2-step
  instance, with the study's proved optima on the cross-check instances, and
  with instances/optima.csv;
- the validator accepts an optimal solution and rejects broken ones;
- the run sets name existing instances and models;
- the analysis flags conflicting optima, picks the best variant as documented,
  leaves invalid runs out of the best known objective, and takes each side's
  limit in the long pairs from its run;
- the study import ignores only what cannot move a result, its library has the
  recorded source digests, and the gaps are the rest.

The solver cross-check is crosscheck.py; `make check` runs both.
"""

from __future__ import annotations

import csv
import ctypes
import itertools
import random
import re
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from common import bench as common_bench
from common import study as common_study
from relu import analysis, bench, optimum, study, validate
from relu.instances import generate

HERE = Path(__file__).resolve().parent
RELU = HERE.parent
LIBS = RELU / "models" / "blackbox_libs.mzn"


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    """The blackbox with its unit test, built from source."""
    build = tmp_path_factory.mktemp("blackboxes")
    src = RELU / "blackboxes"
    subprocess.run(
        ["cmake", "-S", src, "-B", build, "-DRELU_TESTS=ON", "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", build, "--parallel"], check=True, capture_output=True)
    return build


def samples(net: str) -> list[list[int]]:
    with (RELU / "nets" / f"{net}-samples.csv").open() as fh:
        return [[int(v) for v in row] for row in csv.reader(fh)]


@pytest.mark.parametrize("net", bench.NETS)
def test_propagators_against_enumeration(built, net):
    nets = RELU / "nets"
    r = subprocess.run(
        [built / "test_nn", nets / f"{net}.txt", nets / f"{net}-samples.csv"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("net", bench.NETS)
def test_validator_forward_pass_matches_training(net):
    layers, out = validate.load_net(RELU / "nets" / f"{net}.json")
    for *x, y in samples(net):
        assert validate.forward(layers, out, x) == y


# ---------------------------------------------------------------------------
# The installed library
# ---------------------------------------------------------------------------


def _installed() -> ctypes.CDLL:
    if not LIBS.exists():
        pytest.skip("relu/models/blackbox_libs.mzn missing: run software/install.sh relu")
    m = re.search(r'nn_bb_lib = "([^"]+)"', LIBS.read_text())
    dll = ctypes.CDLL(m.group(1))
    dll.fzn_init.restype = ctypes.c_void_p
    dll.fzn_init.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t]
    dll.fzn_free.argtypes = [ctypes.c_void_p]
    i64p = ctypes.POINTER(ctypes.c_int64)
    f64p = ctypes.POINTER(ctypes.c_double)
    size = ctypes.c_size_t
    dll.fzn_blackbox.argtypes = [ctypes.c_void_p, i64p, size, f64p, size, i64p, size, f64p, size]
    return dll


class Propagator:
    def __init__(self, dll: ctypes.CDLL, method: str, net_text: str):
        self.dll = dll
        args = (ctypes.c_char_p * 2)(method.encode(), net_text.encode())
        self.handle = dll.fzn_init(args, 2)
        assert self.handle, f"fzn_init rejected method {method}"

    def __call__(self, values: list[int], n_out: int) -> list[int]:
        a = (ctypes.c_int64 * len(values))(*values)
        b = (ctypes.c_int64 * n_out)()
        self.dll.fzn_blackbox(self.handle, a, len(values), None, 0, b, n_out, None, 0)
        return list(b)

    def close(self):
        self.dll.fzn_free(self.handle)


@pytest.mark.parametrize("net", bench.NETS)
def test_installed_library_value_mode(net):
    p = Propagator(_installed(), "value", (RELU / "nets" / f"{net}.txt").read_text().strip())
    for *x, y in samples(net)[:200]:
        assert p(x, 1) == [y]
    p.close()


@pytest.mark.parametrize("method", ["interval", "linear", "linear-back"])
@pytest.mark.parametrize("net", ["h8x2", "h32x3"])
def test_installed_library_keeps_every_point(net, method):
    """On random small boxes, every point and its output stay inside the new bounds."""
    layers, out = validate.load_net(RELU / "nets" / f"{net}.json")
    p = Propagator(_installed(), method, (RELU / "nets" / f"{net}.txt").read_text().strip())
    rng = random.Random(7)
    lower = [500, 0, 0, 40, 250]
    upper = [700, 20, 10, 100, 350]
    for _ in range(30):
        box = []
        for lo, hi in zip(lower, upper, strict=True):
            a = rng.randint(lo, hi - 2)
            box.append((a, a + 2))
        points = list(itertools.product(*(range(a, b + 1) for a, b in box)))
        ys = [validate.forward(layers, out, list(x)) for x in points]
        # Output bounds a little inside the true range, to make the backward pass prune.
        ylo, yhi = min(ys) + 1, max(ys)
        bounds = [ylo, yhi] + [v for ab in box for v in ab]
        new = p(bounds, len(bounds))
        support = [(x, y) for x, y in zip(points, ys, strict=True) if ylo <= y <= yhi]
        assert support, "the test box must keep some point"
        for x, y in support:
            assert new[0] <= y <= new[1], (box, x, y, new[:2])
            for k, v in enumerate(x):
                assert new[2 + 2 * k] <= v <= new[3 + 2 * k], (box, x, new)
    p.close()


# ---------------------------------------------------------------------------
# Instances and the validator
# ---------------------------------------------------------------------------


def test_cross_check_instances_regenerate():
    assert generate.check(generate.TEST_SPECS) == []


def _enumerate(name: str) -> int:
    """The optimum of a 2-step instance over every job order, level and fan."""
    net_dzn, inst_dzn = bench.data_files(name)
    inst = validate.load_instance(inst_dzn)
    layers, out = validate.load_net(net_dzn.with_suffix(".json"))
    assert inst["n_steps"] == 2
    best = None
    levels, fans = range(inst["max_level"] + 1), range(inst["max_fan"] + 1)
    for order in itertools.permutations(range(2)):
        for l1, f1 in itertools.product(levels, fans):
            x1 = [inst["theta_initial"], l1, f1, inst["activity"][order[0]], inst["ambient"][0]]
            th1 = validate.forward(layers, out, x1)
            if th1 > inst["theta_max"]:
                continue
            for l2, f2 in itertools.product(levels, fans):
                if abs(l2 - l1) > inst["ramp_limit"] or f1 + f2 > inst["fan_budget"]:
                    continue
                if best is not None and l1 + l2 <= best:
                    continue
                x2 = [th1, l2, f2, inst["activity"][order[1]], inst["ambient"][1]]
                if validate.forward(layers, out, x2) <= inst["theta_max"]:
                    best = l1 + l2
    return best


def test_dynamic_program_against_enumeration():
    assert optimum.optimum("h8x2-t2a") == _enumerate("h8x2-t2a") == 37


@pytest.mark.parametrize(
    "name, value",
    [("h8x2-t3a", 48), ("h32x3-t3a", 48), ("h8x2-t4c", 70), ("h32x3-t4c", 70), ("h16x2-t2a", 37)],
)
def test_dynamic_program_matches_the_study_cross_check(name, value):
    assert optimum.optimum(name) == value


@pytest.mark.parametrize("name", ["h8x2-p3a", "h16x3-c4a", "h32x2-c5a"])
def test_optima_file_is_the_dynamic_program(name):
    assert optimum.load()[name] == optimum.optimum(name)


# h8x2/t3a, optimum 48, as Gecode, Chuffed, Huub and CP-SAT prove it.
T3A = {"job": [1, 2, 3], "level": [20, 17, 11], "fan": [2, 2, 1], "theta": [600, 618, 639, 649]}


def _row(name: str) -> dict:
    return {"data_file": ":".join(str(f) for f in bench.data_files(name))}


def _check(name: str, values: dict) -> str | None:
    return validate.validate(_row(name), {"solution": values})


def test_validator_accepts_an_optimal_solution():
    assert _check("h8x2-t3a", T3A | {"objective": 48}) is None


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"level": [20, 17, 12]}, "theta[3]"),
        ({"theta": [600, 618, 639, 650]}, "theta[3]"),
        ({"job": [1, 1, 3]}, "permutation"),
        ({"fan": [5, 5, 5]}, "budget"),
        ({"objective": 49}, "objective"),
        ({"level": [20, 10, 11]}, "ramp"),
    ],
)
def test_validator_rejects_broken_solutions(change, reason):
    found = _check("h8x2-t3a", T3A | {"objective": 48} | change)
    assert found is not None and reason in found, found


def test_validator_rejects_a_solution_for_another_network():
    row = {"data_file": f"{RELU}/nets/h16x2.dzn:{RELU}/instances/h8x2/t3a.dzn"}
    assert "made for h8x2" in validate.validate(row, {"solution": T3A})


def test_run_sets_name_existing_instances_and_models():
    final = [*bench.final_run_sets().values(), *bench.final_highs_run_sets().values()]
    for spec in [*bench.run_sets().values(), *final]:
        for setting, rows in spec.cells.items():
            assert setting in bench.SETTINGS
            for name, model in rows:
                assert all(f.exists() for f in bench.data_files(name)), name
                assert (bench.MODELS_DIR / bench.MODELS[model]).exists(), model


def test_final_grid_runs_only_the_locked_variants_at_300_s():
    sets = bench.final_run_sets()
    assert list(sets) == ["main"]  # the run set analysis.py summarises
    spec = sets["main"]
    assert spec.timeout_s == 300
    expected: dict[str, set[str]] = {}
    for config, (plain, bb) in bench.FINAL_MODELS.items():
        assert config in bench.SETTINGS
        assert plain[1] in bench.PLAIN and bb[1] in bench.BLACKBOX
        # Both sides share the solver and the search; only Chuffed's lazy setting differs.
        for setting, key in (plain, bb):
            assert setting.split("-")[0] == config.split("-")[0]
            assert setting.split("-")[-1] == config.split("-")[-1]
            assert key in bench.MODELS
            assert (bench.MODELS_DIR / bench.MODELS[key]).exists(), key
            expected.setdefault(setting, set()).add(key)
    assert {s: {m for _, m in rows} for s, rows in spec.cells.items()} == expected
    for setting, rows in spec.cells.items():
        cross = [(i, m) for i in bench.MAIN_INSTANCES for m in expected[setting]]
        assert sorted(rows) == sorted(cross)


def test_highs_final_grid_runs_the_locked_highs_variants_at_300_s():
    sets = bench.final_highs_run_sets()
    assert list(sets) == ["highs"]  # the run set the analyses read for HiGHS
    spec = sets["highs"]
    assert spec.timeout_s == 300
    assert set(bench.HIGHS_FINAL_INSTANCES) <= set(bench.MAIN_INSTANCES)
    expected: dict[str, list[tuple[str, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert key in bench.HIGHS_CELLS[setting]
        expected.setdefault(setting, []).extend((i, key) for i in bench.HIGHS_FINAL_INSTANCES)
    assert spec.cells == expected
    # The main grid leaves HiGHS out.
    for spec in bench.final_run_sets().values():
        assert not any(s.startswith("highs") for s in spec.cells)


def test_final_grid_covers_every_solver_and_search():
    configs = set(bench.FINAL_MODELS)
    assert configs == {s.replace("-nolazy", "") for s in bench.CELLS}
    assert bench.FINAL_MODELS["chuffed-step"][0][0] == "chuffed-nolazy-step"
    assert bench.FINAL_MODELS["chuffed-free"][0][0] == "chuffed-nolazy-free"


def test_blackbox_models_never_run_without_lazy_literals():
    for spec in [*bench.run_sets().values(), *bench.final_run_sets().values()]:
        for setting, rows in spec.cells.items():
            if "nolazy" in setting:
                assert {m for _, m in rows} <= set(bench.PLAIN)


# ---------------------------------------------------------------------------
# Analysis, import and gaps
# ---------------------------------------------------------------------------


def _runs(rows: list[tuple]) -> pd.DataFrame:
    cols = ["problem", "model_key", "configuration", "status", "objective", "solved", "time_s"]
    t = pd.DataFrame(rows, columns=cols)
    t["run_set"] = "main"
    t["valid"] = True
    t["outcome"] = t["solved"].map({True: "solved", False: "limit"})
    t["par2"] = t["time_s"].where(t["solved"], 100.0)
    return t


def test_analysis_flags_disagreeing_optima_and_solutions_above_them():
    t = _runs(
        [
            ("a", "dec-max", "gecode-step", "OPTIMAL_SOLUTION", 48, True, 1.0),
            ("a", "value", "gecode-step", "OPTIMAL_SOLUTION", 47, True, 1.0),
            ("b", "dec-max", "gecode-step", "OPTIMAL_SOLUTION", 60, True, 1.0),
            ("b", "value", "chuffed-step", "SATISFIED", 61, False, 50.0),
        ]
    )
    found = analysis.problems(t)
    assert any("a: different optima" in f for f in found)
    assert any("objective 61 above the proved optimum 60" in f for f in found)
    found = analysis.problems(t, {"b": 59})
    assert any("b: proved [60], the dynamic program gives 59" in f for f in found)


def test_analysis_picks_the_variant_that_solves_most_then_lowest_par2():
    t = _runs(
        [
            ("a", "dec-qmax", "huub-step", "OPTIMAL_SOLUTION", 1, True, 9.0),
            ("b", "dec-qmax", "huub-step", "SATISFIED", 1, False, 50.0),
            ("a", "dec-bigm", "huub-step", "OPTIMAL_SOLUTION", 1, True, 2.0),
            ("b", "dec-bigm", "huub-step", "SATISFIED", 1, False, 50.0),
            ("a", "dec-max", "huub-free", "OPTIMAL_SOLUTION", 1, True, 40.0),
            ("b", "dec-max", "huub-free", "OPTIMAL_SOLUTION", 1, True, 40.0),
        ]
    )
    assert analysis.best_variant(t, bench.PLAIN) == ("dec-max", "huub-free")
    assert analysis.best_variant(t[t["model_key"] != "dec-max"], bench.PLAIN) == (
        "dec-bigm",
        "huub-step",
    )


def test_best_known_prefers_a_proved_optimum():
    t = _runs(
        [
            ("a", "dec-max", "gecode-step", "OPTIMAL_SOLUTION", 48, True, 1.0),
            ("b", "dec-max", "gecode-step", "SATISFIED", 70, False, 50.0),
            ("b", "value", "gecode-step", "SATISFIED", 72, False, 50.0),
        ]
    )
    assert analysis.best_known(t) == {"a": 48, "b": 72}
    assert analysis.best_known(t, {"b": 75}) == {"a": 48, "b": 75}


def test_best_known_ignores_invalid_runs():
    t = _runs(
        [
            ("b", "dec-max", "gecode-step", "SATISFIED", 70, False, 50.0),
            ("b", "value", "huub-step", "SATISFIED", 72, False, 50.0),
        ]
    )
    t.loc[1, "valid"] = False
    assert analysis.best_known(t) == {"b": 70}


def test_long_takes_each_sides_limit_from_its_run():
    def runs(rows, run_set, limit_s):
        t = _runs(rows)
        t["run_set"], t["limit_s"] = run_set, limit_s
        t["solver_name"] = t["configuration"].str.split("-").str[0]
        return t

    main = runs([("p", "value", "huub-step", "OPTIMAL_SOLUTION", 5, True, 3.0)], "main", 45)
    long = runs([("p", "dec-qmax", "huub-step", "SATISFIED", 4, False, 300.0)], "long", 280)
    t = analysis.long(pd.concat([main, long], ignore_index=True))
    r = t.set_index("solver").loc["huub"]
    assert (r["plain_limit_s"], r["plain_solved"], r["bb_limit_s"], r["bb_solved"]) == (
        280,
        False,
        45,
        True,
    )


def test_bb_calls_reads_the_library_counters():
    tail = "x\nnn_bb calls: interval=0 linear=0 linear-back=7 value=5 networks=3 live_neurons=9\n"
    assert analysis.bb_calls(tail) == {"bb_calls": 12}
    assert analysis.bb_calls(None) == {"bb_calls": None}


def test_study_import_ignores_only_comments_layout_and_the_library_path(tmp_path):
    theirs, mine = tmp_path / "theirs.mzn", tmp_path / "mine.mzn"
    theirs.write_text(
        '% old comment\ninclude "experimental/blackbox.mzn";\n'
        "function ann: lib(list of string: args) =\n"
        '    blackbox_dll(mzn_resolve_blackbox_source("../blackbox/lib/nn_bb", true), args);\n'
        "constraint x <= 3;\n"
    )
    mine.write_text(
        'include "blackbox_libs.mzn";\ninclude "experimental/blackbox.mzn";\n'
        "% new comment\nfunction ann: lib(list of string: args) = blackbox_dll(nn_bb_lib, args);\n"
        "constraint   x <= 3;  % same\n"
    )
    assert common_study.model_text(theirs) == common_study.model_text(mine)
    mine.write_text(mine.read_text().replace("x <= 3", "x <= 4"))
    assert common_study.model_text(theirs) != common_study.model_text(mine)


def test_study_library_has_the_recorded_source_digests():
    lib = common_study.DEFAULT_SOURCE / study.STUDY_DIR / "blackbox" / "lib"
    libs = sorted(lib.glob("*nn_bb*")) if lib.exists() else []
    if not libs:
        pytest.skip(f"no study library under {lib}")
    assert study._check_library(libs[0]) == []


def test_study_names_map_to_this_experiment():
    r = {
        "instance": "h8x2/p3a",
        "config": "dec-qmax-nolazy",
        "solver": "chuffed",
        "search": "free",
        "identity": {"time_limit_s": 300.0},
    }
    assert study.instance(r) == "h8x2-p3a"
    assert study.model_key(r) == "dec-qmax"
    assert study.configuration(r) == "chuffed-nolazy-free"
    assert study.limit(r) == 300


def test_gaps_are_the_grid_without_the_imported_runs():
    sets = bench.run_sets()
    done = {("h8x2-p3a", "value", "huub-step", 50), ("h8x2-p3a", "value", "huub-step", 300)}
    gaps = common_bench.gaps(sets, done)
    main = gaps["main"].cells
    assert ("h8x2-p3a", "value") not in main["huub-step"]
    assert ("h8x2-p4a", "value") in main["huub-step"]
    total = sum(len(rows) for spec in sets.values() for rows in spec.cells.values())
    left = sum(len(rows) for spec in gaps.values() for rows in spec.cells.values())
    assert total - left == 1
