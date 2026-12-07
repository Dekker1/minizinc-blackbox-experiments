"""Fast checks for the p-dispersion experiment: no search.

- the blackbox library, built from source, propagates what a Python
  restatement of its rule propagates on random bounds, in both modes, and
  aborts on a distance file that does not match the model's checksum;
- the small instances regenerate to the committed files, the published
  reader converts as the authors' readers do, and brute.py agrees with
  exhaustive enumeration;
- the validator accepts real solutions and rejects broken ones;
- the run set names existing models and instances, and the final grid
  runs each configuration's locked formulations at 300 s;
- the study import corrects the fork artefact, keeps no solver peak for a
  run whose solver never started, and the gaps are the cells it lacks;
- the analysis computes the primal integral and the memory ratio as
  documented and its checks catch a decreasing objective, a wrong proved
  optimum and conflicting optima.

The solver cross-check is crosscheck.py; `make check` runs both.
"""

from __future__ import annotations

import ctypes
import itertools
import json
import math
import random
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from common import bench as common_bench
from dispersion import analysis, bench, brute, study, validate
from dispersion.instances import generate, published

HERE = Path(__file__).resolve().parent
DISPERSION = HERE.parent
SMALL = generate.SMALL

# ---------------------------------------------------------------------------
# The blackbox library


@pytest.fixture(scope="session")
def library(tmp_path_factory) -> Path:
    """The library, built from source."""
    build = tmp_path_factory.mktemp("blackboxes")
    src = DISPERSION / "blackboxes"
    subprocess.run(
        ["cmake", "-S", src, "-B", build, "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", build, "--parallel"], check=True, capture_output=True)
    (lib,) = [p for p in build.iterdir() if p.name.startswith("libpdisp_bb.")]
    return lib


class Library:
    """The C entry points of pdisp_bb through ctypes."""

    def __init__(self, path: Path):
        self.lib = ctypes.CDLL(str(path))
        self.lib.fzn_init.restype = ctypes.c_void_p
        self.lib.fzn_init.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t]
        self.lib.fzn_free.argtypes = [ctypes.c_void_p]
        i64p = ctypes.POINTER(ctypes.c_int64)
        dp = ctypes.POINTER(ctypes.c_double)
        self.lib.fzn_blackbox.argtypes = [
            ctypes.c_void_p, i64p, ctypes.c_size_t, dp, ctypes.c_size_t,
            i64p, ctypes.c_size_t, dp, ctypes.c_size_t,
        ]  # fmt: skip

    def init(self, args: list[str]) -> int:
        arr = (ctypes.c_char_p * len(args))(*(a.encode() for a in args))
        return self.lib.fzn_init(arr, len(args))

    def call(self, instance: int, bounds: list[int]) -> list[int]:
        n = len(bounds)
        inp = (ctypes.c_int64 * n)(*bounds)
        out = (ctypes.c_int64 * n)()
        self.lib.fzn_blackbox(instance, inp, n, None, 0, out, n, None, 0)
        return list(out)


def reference(distance, requirement, p: int, bounds: list[int], pair: bool) -> list[int]:
    """The propagation rule of pdisp_bb.cpp's file comment, restated."""
    n = len(distance)
    out = list(bounds)
    obj = 2 * (p + p * n)

    def assigned_ub(j: int, b: int) -> int:
        return 2 * (p + j * n + b) + 1

    z_lb, z_ub = bounds[obj], bounds[obj + 1]
    for i in range(p):
        if bounds[2 * i] != bounds[2 * i + 1]:
            continue
        a = bounds[2 * i] - 1
        for j in range(p):
            if j == i:
                continue
            req = bounds[obj + 2] if pair else requirement[i][j]
            for b in range(n):
                if distance[a][b] < max(req, z_lb):
                    out[assigned_ub(j, b)] = 0
            possible = [distance[a][b] for b in range(n) if bounds[assigned_ub(j, b)] != 0]
            if possible and req <= max(possible) < z_ub:
                z_ub = max(possible)
    out[obj + 1] = z_ub
    return out


def random_bounds(rng: random.Random, n: int, p: int, top: int, pair_req: int | None) -> list[int]:
    b = []
    for _ in range(p):
        if rng.random() < 0.6:
            s = rng.randint(1, n)
            b += [s, s]
        else:
            lo = rng.randint(1, n)
            b += [lo, rng.randint(lo, n)]
    for _ in range(p * n):
        b += rng.choice([[0, 0], [0, 1], [0, 1], [1, 1]])
    lo = rng.randint(0, top)
    b += [lo, rng.randint(lo, top + 10)]
    if pair_req is not None:
        b += [pair_req, pair_req]
    return b


def matrix_text(m) -> str:
    return ",".join(str(x) for row in m for x in row)


def test_library_full_mode_against_reference(library):
    lib = Library(library)
    rng = random.Random(7)
    for stem in ("euclid-n12-p4-s1", "uniform-n16-p5-s2"):
        distance, requirement = validate.load_instance(SMALL / f"{stem}.dzn")
        n, p = len(distance), len(requirement)
        dist = [list(r) for r in distance]
        inst = lib.init([str(n), str(p), matrix_text(dist), matrix_text(requirement)])
        top = max(max(r) for r in dist)
        for _ in range(300):
            bounds = random_bounds(rng, n, p, top, None)
            assert lib.call(inst, bounds) == reference(dist, requirement, p, bounds, False)
        lib.lib.fzn_free(inst)


def test_library_pair_mode_by_reference(library):
    lib = Library(library)
    rng = random.Random(11)
    stem = "euclid-n20-p6-s2"
    meta = json.loads((SMALL / f"{stem}.json").read_text())
    distance, _ = validate.load_instance(SMALL / f"{stem}.dzn")
    dist = [list(r) for r in distance]
    n = len(dist)
    ref = f"@{(SMALL / f'{stem}.dist').resolve()}#{meta['checksum']}"
    inst = lib.init([str(n), ref])
    top = max(max(r) for r in dist)
    for _ in range(300):
        bounds = random_bounds(rng, n, 2, top, rng.randint(0, top // 2))
        assert lib.call(inst, bounds) == reference(dist, None, 2, bounds, True)
    lib.lib.fzn_free(inst)


def test_library_aborts_on_checksum_mismatch(library):
    stem = "euclid-n12-p4-s1"
    meta = json.loads((SMALL / f"{stem}.json").read_text())
    ref = f"@{(SMALL / f'{stem}.dist').resolve()}#{meta['checksum'] + 1}"
    code = (
        "import ctypes, sys\n"
        f"lib = ctypes.CDLL({str(library)!r})\n"
        "lib.fzn_init.restype = ctypes.c_void_p\n"
        f"args = (ctypes.c_char_p * 2)(b'12', {ref.encode()!r})\n"
        "lib.fzn_init(args, 2)\n"
        "sys.exit(0)\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert r.returncode != 0
    assert "does not match the model's" in r.stderr


def test_checksum_matches_the_models_formula():
    distance, _ = validate.load_instance(SMALL / "uniform-n12-p4-s1.dzn")
    meta = json.loads((SMALL / "uniform-n12-p4-s1.json").read_text())
    n = len(distance)
    expected = sum(
        distance[a - 1][b - 1] * ((7919 * a + 104729 * b) % 1000003)
        for a in range(1, n + 1)
        for b in range(1, n + 1)
    )
    assert meta["checksum"] == expected


# ---------------------------------------------------------------------------
# Instances and brute force


def test_small_instances_regenerate():
    assert generate.check() == []


def test_published_reader(tmp_path):
    f = tmp_path / "toy.txt"
    f.write_text("3 2\n0 1 1.25\n0 2 3.5\n1 2 2.0\n0 1 0.5\n")
    d, r = published.read(f, 1)
    assert d == [[0, 12, 35], [12, 0, 20], [35, 20, 0]]
    # distance > 0.5 becomes distance >= 6 at one decimal
    assert r == [[0, 6], [6, 0]]
    d0, r0 = published.read(f, 0)
    assert d0[0][1] == 1 and r0[0][1] == 1


def test_published_benchmark_is_fifty_instances():
    stems = published.stems()
    assert len(stems) == len(set(stems)) == 50
    for stem in stems:
        assert published.directory(stem).name == f"k{analysis.precision(stem)}"


def exhaustive(distance, requirement):
    n, p = len(distance), len(requirement)
    best = None
    for sites in itertools.permutations(range(n), p):
        if all(
            distance[sites[i]][sites[j]] >= requirement[i][j]
            for i in range(p)
            for j in range(i + 1, p)
        ):
            v = min(distance[sites[i]][sites[j]] for i in range(p) for j in range(i + 1, p))
            best = v if best is None else max(best, v)
    return best


def test_brute_force_against_enumeration():
    rng = random.Random(3)
    for _ in range(40):
        n, p = rng.randint(4, 7), rng.randint(2, 4)
        d = [[0] * n for _ in range(n)]
        for a in range(n):
            for b in range(a + 1, n):
                d[a][b] = d[b][a] = rng.randint(1, 30)
        r = [[0] * p for _ in range(p)]
        for i in range(p):
            for j in range(i + 1, p):
                r[i][j] = r[j][i] = rng.choice([0, 0, rng.randint(1, 20)])
        result = brute.optimum(d, r)
        expected = exhaustive(d, r)
        assert (result[0] if result else None) == expected
        if result:
            assert validate.check(d, r, result[1], result[0]) is None


# ---------------------------------------------------------------------------
# The validator


def test_validator():
    distance, requirement = validate.load_instance(SMALL / "euclid-n12-p4-s1.dzn")
    value, sites = brute.optimum(distance, requirement)
    assert validate.check(distance, requirement, sites, value) is None
    assert validate.check(distance, requirement, sites, value - 1) is None
    assert "exceeds" in validate.check(distance, requirement, sites, value + 1)
    assert "distinct" in validate.check(distance, requirement, [sites[0]] * 4, 0)
    assert "out of range" in validate.check(distance, requirement, [0, *sites[1:]], 0)
    assert "expected 4" in validate.check(distance, requirement, sites[:3], 0)
    # Positions 1 and 4 need 105; find two sites closer than that.
    a, b = next((a, b) for a in range(12) for b in range(12) if a != b and distance[a][b] < 105)
    rest = [s for s in range(1, 13) if s not in (a + 1, b + 1)][:2]
    assert "below the required" in validate.check(distance, requirement, [a + 1, *rest, b + 1], 0)


def test_validate_reads_the_row():
    stem = "euclid-n12-p4-s1"
    row = {"data_file": bench.data_files(stem, "bbpair", SMALL)}
    distance, requirement = validate.load_instance(SMALL / f"{stem}.dzn")
    value, sites = brute.optimum(distance, requirement)
    assert validate.validate(row, {"solution": {"site": sites, "objective": value}}) is None
    bad = {"solution": {"site": sites, "objective": value + 1}}
    assert validate.validate(row, bad) is not None


# ---------------------------------------------------------------------------
# The run set


def test_run_set_names_existing_files():
    for key in bench.MODELS:
        assert bench.model_file(key).exists()
        assert bench.model_key(str(bench.model_file(key))) == key
    for setting, keys in bench.FORMULATIONS.items():
        assert setting in bench.SETTINGS
        assert set(keys) <= set(bench.MODELS)
    files = bench.data_files("x-k0", "bbpair", Path("/d")).split(":")
    assert files == ["/d/x-k0.dzn", "/d/x-k0.bb.dzn"]
    assert bench.data_files("x-k0", "tuple", Path("/d")) == "/d/x-k0.dzn"


def test_gaps():
    todo = {"chuffed": [("a", "tuple"), ("a", "bbpair")], "gecode": [("a", "tuple")]}
    sets = {"pub": common_bench.RunSet(todo, 180)}
    done = {("a", "tuple", "gecode", 180), ("a", "bbpair", "chuffed", 180)}
    assert common_bench.gaps(sets, done) == {
        "pub": common_bench.RunSet({"chuffed": [("a", "tuple")]}, 180)
    }
    # An imported run at another time limit does not cover a cell.
    other = {("a", "tuple", "gecode", 60), ("a", "bbpair", "chuffed", 180)}
    assert common_bench.gaps(sets, other)["pub"].cells == {
        "chuffed": [("a", "tuple")],
        "gecode": [("a", "tuple")],
    }


def test_run_sets_are_pub_and_highs_at_the_limit():
    sets = bench.run_sets()
    assert list(sets) == [bench.RUN_SET, bench.HIGHS_RUN_SET]
    assert all(spec.timeout_s == bench.TIMEOUT_S for spec in sets.values())
    assert sets[bench.RUN_SET].cells == bench.cells()
    assert sets[bench.HIGHS_RUN_SET].cells == bench.cells(bench.HIGHS_FORMULATIONS)


def test_final_grid_is_the_locked_variants_at_300_s():
    sets = bench.final_run_sets()
    assert list(sets) == [bench.RUN_SET]  # the directory analysis.py reads
    spec = sets[bench.RUN_SET]
    assert spec.timeout_s == bench.FINAL_TIMEOUT_S == 300
    assert set(spec.cells) == set(bench.FINAL_MODELS)
    assert set(bench.FINAL_MODELS) == set(bench.SETTINGS) - set(bench.HIGHS_FORMULATIONS)
    stems = published.stems()
    for setting, rows in spec.cells.items():
        plain, blackbox = bench.FINAL_MODELS[setting]
        assert not bench.MODELS[plain][1] and bench.MODELS[blackbox][1]
        keys = [plain, blackbox, *bench.FINAL_REFERENCE.get(setting, ())]
        assert set(keys) <= set(bench.MODELS)
        assert set(keys) <= set(bench.FORMULATIONS[setting])
        assert sorted(rows) == sorted((i, m) for i in stems for m in keys)
    assert bench.FINAL_REFERENCE == {"gecode": ("native",)}
    # The preliminary run set is unchanged.
    assert bench.run_sets()[bench.RUN_SET].timeout_s == 180


def test_highs_final_grid_runs_the_locked_highs_formulations_at_300_s():
    sets = bench.final_highs_run_sets()
    assert list(sets) == [bench.HIGHS_RUN_SET]  # the run set highs-blackbox/extract.py reads
    spec = sets[bench.HIGHS_RUN_SET]
    assert spec.timeout_s == bench.FINAL_TIMEOUT_S == 300
    assert set(bench.HIGHS_FINAL_INSTANCES) <= set(published.stems())
    assert len(set(bench.HIGHS_FINAL_INSTANCES)) == len(bench.HIGHS_FINAL_INSTANCES)
    expected: dict[str, list[tuple[str, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert setting == "highs" and key in bench.HIGHS_FORMULATIONS[setting]
        expected.setdefault(setting, []).extend((i, key) for i in bench.HIGHS_FINAL_INSTANCES)
    assert spec.cells == expected
    [(_, plain), (_, blackbox)] = bench.HIGHS_FINAL
    assert not bench.MODELS[plain][1] and bench.MODELS[blackbox][1]
    assert sum(len(rows) for rows in spec.cells.values()) <= 16
    # The main grid leaves HiGHS out.
    for spec in bench.final_run_sets().values():
        assert not any(s.startswith("highs") for s in spec.cells)


def test_gaps_against_the_study_are_chuffed_fixed():
    if not study.RECORDS.exists():
        pytest.skip("run study.py first")
    sets = bench.run_sets()
    gaps = common_bench.gaps(sets, study.done())
    assert set(gaps) == {bench.RUN_SET, bench.HIGHS_RUN_SET}
    assert gaps[bench.HIGHS_RUN_SET] == sets[bench.HIGHS_RUN_SET]
    cells = gaps[bench.RUN_SET].cells
    assert set(cells) == {"chuffed"}
    assert len(cells["chuffed"]) == 100


# ---------------------------------------------------------------------------
# The study import


def record(config: str, *, outcome="timeout", seen=True, peak=500.0, trace=None, sols=()):
    m = {
        "peak_solver_rss_mb": peak,
        "peak_compiler_rss_mb": 60.0,
        "solver_seen_s": 3.0 if seen else None,
        "rss_trace": trace if trace is not None else [[1.0, 50.0, peak]],
        "load_before": 1.0,
    }
    return {
        "instance": "bins-n500-p50-i1-k0",
        "config": config,
        "outcome": outcome,
        "valid": True,
        "validation": None,
        "identity": {"time_limit_s": 180.0},
        "status": "SATISFIED" if sols else "UNKNOWN",
        "objective": sols[-1][1] if sols else None,
        "wall_s_median": 180.0,
        "flat_time_s": 2.0,
        "solve_time_s_median": 178.0,
        "nodes": None,
        "failures": None,
        "solved_within_limit": False,
        "solutions": [{"time": t, "objective": o} for t, o in sols],
        "measurements": [m],
    }


def test_solver_peak_fork_artefact():
    # The polled peak exceeds the trace maximum by the compiler's resident set.
    m = {"peak_solver_rss_mb": 900.0, "rss_trace": [[1, 400.0, 0.0], [3, 0.0, 500.0]]}
    assert study.solver_peak(m) == (500.0, True)
    m = {"peak_solver_rss_mb": 520.0, "rss_trace": [[1, 400.0, 0.0], [3, 0.0, 500.0]]}
    assert study.solver_peak(m) == (520.0, False)


def test_study_load(tmp_path):
    path = tmp_path / "records.jsonl"
    rows = [
        record("c-bbpair", sols=[(10.0, 5), (20.0, 7)]),
        record("c-tuple", outcome="memout", peak=10100.0),
        record("gs-bb", seen=False, peak=0.0),
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    t = study.load(path)
    assert list(t["configuration"]) == ["chuffed-free"] * 2 + ["gecode"]
    assert list(t["model_key"]) == ["bbpair", "tuple", "bb"]
    assert list(t["outcome"]) == ["limit", "memout", "limit"]
    assert t["objective_trace"][0] == [(10.0, 5), (20.0, 7)]
    assert list(t["solutions"]) == [2, 0, 0]  # a count, as the collector's
    assert math.isnan(t["peak_rss_mb"][2]) and not t["solver_started"][2]
    assert study.done(path) == {
        ("bins-n500-p50-i1-k0", "bbpair", "chuffed-free", 180),
        ("bins-n500-p50-i1-k0", "tuple", "chuffed-free", 180),
        ("bins-n500-p50-i1-k0", "bb", "gecode", 180),
    }


def test_study_maps_every_configuration():
    for name, key in study.CONFIGS.values():
        assert key in bench.MODELS
        assert name in bench.SETTINGS or name in study.STUDY_ONLY
        if name in bench.SETTINGS:
            assert key in bench.FORMULATIONS[name]


# ---------------------------------------------------------------------------
# The analysis


def test_primal_integral():
    assert analysis.primal_integral([(0.0, 10)], 10, 100) == 0.0
    assert analysis.primal_integral([], 10, 100) == 1.0
    # gap 1 for 50 s, then 0.5 for 50 s
    assert analysis.primal_integral([(50.0, 5)], 10, 100) == pytest.approx(0.75)
    assert analysis.primal_integral([(50.0, 5), (75.0, 10)], 10, 100) == pytest.approx(0.625)


def run_row(problem, model, config, *, objective=None, sols=(), status="UNKNOWN", **kw):
    row = {
        "problem": problem,
        "model_key": model,
        "configuration": config,
        "outcome": "limit",
        "status": status,
        "objective": objective,
        "objective_trace": list(sols),
        "memout": False,
        "solver_started": True,
        "peak_rss_mb": 100.0,
        "compiler_rss_mb": 50.0,
        "invalid_reason": None,
        "limit_s": 100,
        "data_file": "",
        "source": "test",
    }
    row.update(kw)
    return row


def test_measures_and_compare():
    t = pd.DataFrame(
        [
            run_row("i1", "tuple", "chuffed", memout=True, outcome="memout", peak_rss_mb=9000.0),
            run_row("i1", "bbpair", "chuffed", objective=10, sols=[(0.0, 10)], peak_rss_mb=500.0),
            run_row("i2", "tuple", "chuffed", objective=4, sols=[(50.0, 4)], peak_rss_mb=400.0),
            run_row("i2", "bbpair", "chuffed", objective=8, sols=[(0.0, 8)], peak_rss_mb=100.0),
            run_row("i3", "tuple", "chuffed", solver_started=False, peak_rss_mb=math.nan),
            run_row("i3", "bbpair", "chuffed", solver_started=False, peak_rss_mb=math.nan),
        ]
    )
    m = analysis.measures(t)
    assert m["solver_mb"][0] == bench.MEM_CAP_MB  # a memout at the cap
    assert list(m["compile_limit"]) == [False] * 4 + [True, True]
    assert list(m["gap"])[:4] == [1.0, 0.0, 0.5, 0.0]
    c = analysis.compare(m, "chuffed", "tuple", "bbpair")
    assert c["both_started"] == 2
    assert c["memory_ratio"] == pytest.approx(math.sqrt(20.0 * 4.0))
    assert (c["a_better"], c["equal"], c["b_better"]) == (0, 1, 2)
    assert c["memout_a"] == 1 and c["memout_b"] == 0


def test_checks():
    stem = "euclid-n12-p4-s1"
    data = bench.data_files(stem, "tuple", SMALL)
    distance, requirement = validate.load_instance(SMALL / f"{stem}.dzn")
    value, sites = brute.optimum(distance, requirement)
    good = run_row(
        stem, "tuple", "gecode", objective=value, sols=[(1.0, value)],
        status="OPTIMAL_SOLUTION", outcome="solved", data_file=data, last_sites=sites,
    )  # fmt: skip
    assert analysis.checks(pd.DataFrame([good])) == []
    falling = dict(good, objective_trace=[(1.0, value), (2.0, value - 1)], status="SATISFIED")
    assert any("decreases" in p for p in analysis.checks(pd.DataFrame([falling])))
    wrong = dict(good, objective=value - 1)
    problems = analysis.checks(pd.DataFrame([good, dict(wrong, model_key="bbpair")]))
    assert any("the solution has" in p for p in problems)
    assert any("different proved optima" in p for p in problems)


def test_memory_ratio_refuses_a_zero_peak():
    # metrics.geomean: a peak of 0 is an error, not a value to drop silently.
    t = pd.DataFrame(
        [
            run_row("i1", "tuple", "chuffed", peak_rss_mb=0.0),
            run_row("i1", "bbpair", "chuffed", peak_rss_mb=100.0),
        ]
    )
    with pytest.raises(ValueError):
        analysis.compare(analysis.measures(t), "chuffed", "tuple", "bbpair")


def write_run_set(run_dir: Path, stem: str, solutions: list[tuple[float, list[int], int]]) -> None:
    """A one-run run set as common/bench.py and mzn-bench lay it out, 60 s limit."""
    run_dir.mkdir(parents=True)
    instances = run_dir / "instances-submitted.csv"
    instances.write_text(
        "problem,model,data_file\n"
        f"{stem},{bench.model_file('tuple')},{bench.data_files(stem, 'tuple', SMALL)}\n"
    )
    record = {"instances": str(instances), "configurations": ["gecode"], "timeout_s": 60.0}
    (run_dir / "run.json").write_text(json.dumps(record))
    (run_dir / "1_gecode_stats.yml").write_text(
        f"status: SATISFIED\nobjective: {solutions[-1][2]}\nmethod: maximize\ntime: 60.5\n"
    )
    sols = "".join(
        f"- time: {t}\n  solution:\n    site: {sites}\n    objective: {o}\n"
        for t, sites, o in solutions
    )
    (run_dir / "1_gecode_sol.yml").write_text(sols)


def test_collect_runs_takes_the_limit_and_solutions_from_the_collector(tmp_path, monkeypatch):
    stem = "euclid-n12-p4-s1"
    distance, requirement = validate.load_instance(SMALL / f"{stem}.dzn")
    value, sites = brute.optimum(distance, requirement)
    first = value - 1
    write_run_set(
        tmp_path / "smoke" / bench.RUN_SET / "gecode",
        stem,
        [(1.5, sites, first), (6.0, sites, value)],
    )
    monkeypatch.setattr(bench, "RESULTS", tmp_path)
    t = analysis.collect_runs("smoke")
    (r,) = t.itertuples()
    assert r.limit_s == 60.0  # run.json's, not bench.TIMEOUT_S
    assert r.solutions == 2  # the collector's count
    assert r.objective_trace == [(1.5, first), (6.0, value)]
    assert r.last_sites == sites
    assert r.model_key == "tuple" and r.source == "smoke" and r.valid
    assert "trace" not in t
    m = analysis.measures(t)
    # gap 1 for 1.5 s, then 1/value until 6 s, then 0, over 60 s
    assert m["pi"][0] == pytest.approx((1.5 + 4.5 / value) / 60)
