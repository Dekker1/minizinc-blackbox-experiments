"""Fast checks for the Gini/Spread experiment: no search, seconds in total.

- every configuration in bench.py compiles against both models, which catches a
  missing parameter or a broken blackbox annotation before a cluster run does
- the C++ value blackboxes compute the same numbers as the decompositions
- Chuffed loads every blackbox library and solves with it, and the MiniZinc
  bounds propagators agree with the value blackboxes once X is fixed, and fix v
  there
"""

from __future__ import annotations

import ctypes
import importlib.util
import shutil
import subprocess
from itertools import combinations
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Loaded under its own name: windfarm/ also has a bench.py, and both test suites
# run in one pytest process from the repository root.
_spec = importlib.util.spec_from_file_location("gini_spread_bench", ROOT / "bench.py")
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)

LIB = ROOT.parent / "software" / "install" / "lib"
INSTANCE = "instances/dzn/ta47_3a_alloc1.dzn"

pytestmark = pytest.mark.skipif(
    shutil.which("minizinc") is None or not (ROOT / "models" / "blackbox_libs.mzn").exists(),
    reason="needs the built software: ./software/install.sh && source ./env.sh",
)


@pytest.mark.parametrize("objective", ["MinDis", "MaxEff"])
@pytest.mark.parametrize("measure", ["spread", "gini"])
@pytest.mark.parametrize("config", list(bench.CONFIGURATIONS))
def test_configuration_compiles(objective, measure, config, tmp_path):
    solver, mode = bench.CONFIGURATIONS[config]
    rule = objective if objective == "MinDis" else f"MaxEff{measure.capitalize()}"
    bounds = f"instances/bounds/{rule}/ta47_3a_alloc1_{rule}.dzn"
    result = subprocess.run(
        ["minizinc", "--solver", solver, "-c", "--fzn", str(tmp_path / "m.fzn"),
         f"models/jobshop_{measure}.mzn", INSTANCE, bounds,
         "-D", f"mode={mode}; Case={objective};"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr


def call_value_blackbox(name: str, values: list[int]) -> int:
    lib = ctypes.CDLL(str(next(LIB.glob(f"lib{name}.*"))))
    n = len(values)
    inp = (ctypes.c_int64 * n)(*values)
    out = (ctypes.c_int64 * 1)()
    lib.fzn_blackbox(None, inp, ctypes.c_size_t(n), None, ctypes.c_size_t(0),
                     out, ctypes.c_size_t(1), None, ctypes.c_size_t(0))
    return out[0]


@pytest.mark.parametrize("xs", [[3, 3, 3], [1, 5, 9, 2], [10, 0, 7, 7, 4]])
def test_value_blackboxes_match_decompositions(xs):
    n, total = len(xs), sum(xs)
    # spread_decomp: (scale * sum((n x_i - S)^2)) div n^3, scale 1
    spread = sum((n * x - total) ** 2 for x in xs) // n**3
    assert call_value_blackbox("spread_val", xs + [1]) == spread
    # gini_decomp: ((sum |x_i - x_j| * scale) div n) div S, scale 10000
    diffs = sum(abs(a - b) for a, b in combinations(xs, 2))
    gini = ((diffs * 10000) // n) // total
    assert call_value_blackbox("gini_val", xs + [10000]) == gini


def solve_with(predicate: str, xs: list[int], tmp_path: Path, goal: str = "minimize") -> int:
    """Fix X, minimise (or maximise) v under `predicate`, and return v. Runs fzn-chuffed, so the
    library goes through the solver's own dlopen, as in a real run."""
    model = tmp_path / "probe.mzn"
    n = len(xs)
    if predicate == "spread_BB":
        call = "spread_BB(v, X, sum(X), 1)"
    elif predicate == "gini_BB":
        call = "gini_BB(v, X, 10000)"
    else:
        scale = 1 if predicate.startswith("spread") else 10000
        call = f"{predicate}(v, X, {scale})"
    model.write_text(
        f'include "{ROOT / "models" / "blackbox_impl.mzn"}";\n'
        f"array[1..{n}] of var 0..20: X = {xs};\n"
        "var 0..1000000: v;\n"
        f"constraint {call};\n"
        f"solve {goal} v;\n"
        'output ["\\(v)"];\n'
    )
    result = subprocess.run(
        ["minizinc", "--solver", "org.chuffed.chuffed", str(model)],
        cwd=ROOT / "models", capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "==========" in result.stdout, result.stdout + result.stderr
    return int(result.stdout.split()[0])


@pytest.mark.parametrize("measure", ["spread", "gini"])
@pytest.mark.parametrize("xs", [[1, 5, 9, 2], [4, 4, 4]])
def test_chuffed_loads_blackboxes(measure, xs, tmp_path):
    bounds = solve_with(f"{measure}_BB", xs, tmp_path)
    value = solve_with(f"{measure}_BB_val", xs, tmp_path)
    assert bounds == value


@pytest.mark.parametrize("measure", ["spread", "gini"])
@pytest.mark.parametrize("xs", [[1, 5, 9, 2], [4, 4, 4]])
def test_bounds_blackbox_fixes_v_once_x_is_fixed(measure, xs, tmp_path):
    # A lower bound alone lets v take any larger value, which maximising shows.
    assert solve_with(f"{measure}_BB", xs, tmp_path, "maximize") == solve_with(
        f"{measure}_BB_val", xs, tmp_path
    )


def test_each_configuration_is_its_own_run_set(monkeypatch, tmp_path):
    """One array job per configuration: four together are over M3's MaxArraySize of 1001."""
    commands, scheduled = [], []
    monkeypatch.setattr(bench.subprocess, "run", lambda cmd, check: commands.append(cmd))
    monkeypatch.setattr(
        bench.harness,
        "submit",
        lambda staged, configs, out, timeout, **kw: scheduled.append(
            {"instances": staged, "configurations": configs, "output_dir": out, **kw}
        ),
    )
    monkeypatch.setattr(bench, "SLURM_PARTITION", "test")
    argv = ["bench.py", "MinDis", "--slurm", "--out", str(tmp_path), "--timeout", "300"]
    monkeypatch.setattr("sys.argv", argv)
    bench.main()
    assert scheduled == []
    assert [c[c.index("--configurations") + 1] for c in commands] == list(bench.CONFIGURATIONS)
    for c in commands:
        assert c[2] == "MinDis" and "--slurm" in c
        assert c[c.index("--out") + 1] == str(tmp_path.resolve())
        assert c[c.index("--timeout") + 1] == "300.0"

    # A child: one configuration, in a directory of its own, with every instance.
    monkeypatch.setattr("sys.argv", commands[1][1:2] + commands[1][2:])
    bench.main()
    (kw,) = scheduled
    assert [c.name for c in kw["configurations"]] == ["chuffed-bb"]
    assert kw["output_dir"] == tmp_path.resolve() / "chuffed-bb"
    with kw["instances"].open() as fh:
        n = sum(1 for _ in fh) - 1
    assert n == 320 and n * len(kw["configurations"]) <= 1001
