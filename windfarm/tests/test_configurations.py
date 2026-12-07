"""Every (benchmark, configuration) pair must actually compile.

This is the check that was missing. `bench.py` supplies model parameters through
mzn-bench's `extra_data`, and MiniZinc rejects two opposite mistakes:

  - a declared-but-unassigned parameter that nothing supplies
        symbol error: variable `use_bound' must be defined
  - a parameter supplied here *and* assigned in the model
        type error: multiple assignment to the same variable

Both are invisible until a solver runs, and both took out an entire round of
cluster jobs -- fjsspw's 42 MiniZinc runs died on the first, tablealloc's 24 on
the second, because `lns_percentage` was made configurable in two of the three
models and not the third.

Compiling (`minizinc -c`) is enough to catch both and costs no search, so this
stays fast enough to sit in `make check`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench import HIGHS_CONFIGURATIONS, highs_configurations, mzn_configurations
from harness import read_instances

BENCHMARKS = ["windfarm"]


def configurations(benchmark: str, run_dir: Path) -> list:
    """Every MiniZinc configuration; the HiGHS ones write their solver configs to run_dir."""
    return [*mzn_configurations(benchmark), *highs_configurations(benchmark, run_dir)]


def pairs():
    for benchmark in BENCHMARKS:
        for name in [c.name for c in mzn_configurations(benchmark)] + list(HIGHS_CONFIGURATIONS):
            yield benchmark, name


@pytest.mark.skipif(shutil.which("minizinc") is None, reason="minizinc not on PATH")
@pytest.mark.parametrize(
    ("benchmark", "name"),
    list(pairs()),
    ids=[f"{b}-{n}" for b, n in pairs()],
)
def test_configuration_compiles(benchmark: str, name: str, tmp_path: Path) -> None:
    config = {c.name: c for c in configurations(benchmark, tmp_path)}[name]
    instances_csv = ROOT / "models" / benchmark / "instances.csv"
    if not instances_csv.exists():
        pytest.skip(f"run `uv run python gen_data.py {benchmark}` first")

    first = read_instances(instances_csv)[0]
    model = [str(p) for p in first.model_files]
    data = [str(p) for p in first.data_files]

    # Exactly what mzn-bench does with extra_data, in the form the CLI takes.
    assignments = "; ".join(f"{k}={v}" for k, v in config.extra_data.items())

    result = subprocess.run(
        ["minizinc", "--solver", config.solver.id, "-c", "--output-fzn-to-stdout",
         *model, *data, "-D", assignments],
        capture_output=True, text=True, cwd=tmp_path, check=False,
    )
    assert result.returncode == 0, (
        f"{benchmark} / {config.name} does not compile with "
        f"extra_data={config.extra_data}\n{result.stderr.strip()}"
    )


@pytest.mark.parametrize("benchmark", BENCHMARKS)
def test_model_declares_every_supplied_parameter(benchmark: str, tmp_path: Path) -> None:
    """Catch a surplus parameter without needing a solver.

    Cheaper than compiling and it localises the error better: if bench.py sends
    something the model never mentions, name it.
    """
    model_path = ROOT / "models" / benchmark / f"{benchmark}.mzn"
    if not model_path.exists():
        pytest.skip(f"{model_path} missing")
    text = model_path.read_text()

    for config in configurations(benchmark, tmp_path):
        for name in config.extra_data:
            assert f"{name};" in text or f"{name} " in text, (
                f"{benchmark} / {config.name} supplies '{name}', which "
                f"{model_path.name} never declares"
            )
