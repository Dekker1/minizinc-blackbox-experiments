"""Checks for the wind farm benchmark.

The important one is `test_reproduces_published_iea37_aep`: it ties our oracle to
numbers published by IEA Wind Task 37, so a wrong wake model, turbine or wind
rose shows up as a mismatch rather than as plausible-looking energy figures.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bb.windfarm import SCALE, WindFarm, _registry, _wind_farm_model

MODELS = ROOT / "models" / "windfarm"
INSTANCES = sorted(MODELS.glob("*.json"))

# The `default:` layouts shipped in IEA37's iea37-ex*.yaml, in MWh.
PUBLISHED_BASELINE_AEP = {16: 366941.57116, 36: 737883.09851, 64: 1294974.2977}


def load(path: Path) -> WindFarm:
    if not path.exists():
        pytest.skip("run `uv run python gen_data.py windfarm` first")
    inst = WindFarm(**json.loads(path.read_text()))
    _registry(inst)
    return inst


@pytest.fixture(scope="module")
def instance() -> WindFarm:
    return load(MODELS / "wf-16-coarse.json")


@pytest.mark.parametrize("n_wt", sorted(PUBLISHED_BASELINE_AEP))
def test_reproduces_published_iea37_aep(n_wt: int) -> None:
    """Our oracle must agree with the published IEA37 Case Study 1 baselines.

    PyWake's `IEA37SimpleBastankhahGaussian` warns that it is not the setup used
    in the literature; `IEA37CaseStudy1` is, and this is what pins that choice.
    """
    from py_wake.examples.data.iea37 import IEA37Site

    x, y = IEA37Site(n_wt).initial_position.T
    aep_mwh = float(_wind_farm_model(n_wt).aep(x, y).sum()) * 1000
    assert aep_mwh == pytest.approx(PUBLISHED_BASELINE_AEP[n_wt], rel=1e-6)


def test_random_solutions_are_feasible(instance: WindFarm) -> None:
    rng = np.random.default_rng(0)
    for _ in range(20):
        assert instance.is_feasible(instance.random_solution(rng))


def test_repair_yields_feasible_layouts(instance: WindFarm) -> None:
    rng = np.random.default_rng(1)
    for _ in range(30):
        x = [int(v) for v in rng.integers(0, instance.n_candidates, size=instance.n_turbines)]
        fixed = instance.repair(x, rng)
        assert fixed is not None
        assert instance.is_feasible(fixed)


def test_conflict_pairs_agree_with_feasibility(instance: WindFarm) -> None:
    """The .dzn's clauses and the Python feasibility check must mean the same thing.

    They are the two halves of the comparison -- if MiniZinc forbids a layout the
    baselines are allowed, the two are not solving the same problem.
    """
    pairs = instance.conflict_pairs()
    assert pairs, "no conflicting pairs; the spacing rule would constrain nothing"
    rng = np.random.default_rng(2)
    for a, b in [pairs[i] for i in rng.choice(len(pairs), size=min(20, len(pairs)))]:
        others = instance.random_solution(rng)[: instance.n_turbines - 2]
        layout = [a, b, *[o for o in others if o not in (a, b)]][: instance.n_turbines]
        if len(layout) == instance.n_turbines:
            assert not instance.is_feasible(layout), f"({a}, {b}) conflict but pass as feasible"


@pytest.mark.parametrize("path", INSTANCES[:3], ids=lambda p: p.stem)
def test_blackbox_matches_python(path: Path) -> None:
    """The subprocess MiniZinc talks to must agree with the object baselines call."""
    inst = load(path)
    rng = np.random.default_rng(7)
    layouts = [inst.random_solution(rng) for _ in range(3)]

    # The model sends one 0/1 per candidate, in candidate order.
    lines = []
    for chosen in layouts:
        flags = [0] * inst.n_candidates
        for c in chosen:
            flags[c] = 1
        lines.append(",".join(map(str, flags)) + ";\n")

    proc = subprocess.run(
        [sys.executable, str(ROOT / "bb" / "windfarm.py"), str(path)],
        input="".join(lines), capture_output=True, text=True,
        env={"BB_LOG": "0", "PATH": "/usr/bin:/bin"}, check=True,
    )
    from_subprocess = [int(ln.split(";")[0]) for ln in proc.stdout.splitlines() if ln.strip()]
    assert from_subprocess == [inst.evaluate(x) for x in layouts]


def test_objective_bound_covers_attainable_energy() -> None:
    """A too-small domain would silently make the model UNSATISFIABLE (FINDINGS.md #3b)."""
    for path in INSTANCES:
        inst = load(path)
        rng = np.random.default_rng(3)
        attained = max(inst.evaluate(inst.random_solution(rng)) for _ in range(3))
        assert 0 < attained < inst.max_aep_scaled, path.stem
    assert SCALE == 100


def test_layout_order_does_not_change_energy(instance: WindFarm) -> None:
    """A layout is a set; the cache keys on the sorted selection and must be right."""
    rng = np.random.default_rng(5)
    chosen = instance.random_solution(rng)
    shuffled = list(rng.permutation(chosen))
    assert instance.evaluate(chosen) == instance.evaluate(shuffled)
