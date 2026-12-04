#!/usr/bin/env python3
"""Re-score every run's final solution, independently of the search that found it.

Two reasons nothing should go in the paper without this.

*The objective may be noisy.* A simulation-based benchmark estimates its objective from
a finite number of replications, and every method reports the best value it saw.
Best-of-many on a noisy estimate is optimistically biased, and biased more for the
method that looked hardest -- so the search that made the most evaluations wins on
luck alone. Re-scoring each finalist once, at a higher replication count and on a
seed no search ever used, removes both.

*A reported solution might not be feasible.* The recorded objective is whatever
produced it; this checks the solution itself against the benchmark's own
feasibility test, which is also a cross-check that the MiniZinc model and the
Python `Problem` agree about what is allowed.

    uv run python validate.py windfarm results/windfarm validated.csv

Deterministic benchmarks (`windfarm`) have no seed to hold out; there the check is
feasibility plus a recomputation of the objective, which catches a solution that
was recorded wrong.
"""

from __future__ import annotations

import argparse
import csv
import importlib
from dataclasses import fields
from pathlib import Path

from ruamel.yaml import YAML

from harness import read_instances

yaml = YAML(typ="safe")

# Held-out seed for the final scoring. Search seeds are 0..n; this is nowhere
# near them, so no method can have tuned itself to this particular noise.
VALIDATION_SEED = 987_654_321


def true_configuration(sol_path: Path) -> str:
    """The configuration name a result belongs to, from its content -- not its filename.

    Baseline result files are named `<row>_<configuration>-seed<k>_sol.yml`
    precisely so that concurrent seeds cannot clobber each other's file
    (harness.ResultWriter.file_id); parsing "configuration" back out of that name
    would recover "baseline-ils-seed3" and put every seed in its own row instead
    of one grouped "baseline-ils". The stats file is always written -- even for a
    run that found no solution -- and carries the real value untouched by that.
    """
    stats_path = sol_path.with_name(sol_path.name.replace("_sol.yml", "_stats.yml"))
    if stats_path.exists():
        blob = yaml.load(stats_path.read_text())
        if isinstance(blob, dict) and "configuration" in blob:
            return blob["configuration"]
    # Only reachable if a stats file is missing, which nothing here should ever
    # produce; parsing the filename is better than crashing on a stray file.
    _, _, configuration = sol_path.stem.partition("_")
    return configuration.removesuffix("_sol")


def final_solution(sol_path: Path) -> dict | None:
    """The last recorded incumbent, or None if the run never found one.

    mzn-bench appends a terminating entry carrying only a status, so the last
    entry is not necessarily a solution.
    """
    entries = yaml.load(sol_path.read_text()) or []
    with_solution = [e for e in entries if isinstance(e, dict) and "solution" in e]
    return with_solution[-1] if with_solution else None


def rescored_instance(module, data_files: list[Path], reps: int | None):
    """Load the instance with the validation seed and a higher replication count.

    Done by rebuilding the dataclass rather than by adding an API: whether a
    benchmark has `seed` and `reps` at all is a property of its oracle, and a
    deterministic one simply has neither.
    """
    instance = module.load(data_files)
    names = {f.name for f in fields(type(instance))}
    if "seed" in names:
        instance.seed = VALIDATION_SEED
    if reps is not None and "reps" in names:
        instance.reps = reps
    if hasattr(instance, "__post_init__"):
        instance.__post_init__()
    return instance


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("benchmark")
    p.add_argument("results_dir", type=Path)
    p.add_argument("out_csv", type=Path)
    p.add_argument("--instances", type=Path, default=None)
    p.add_argument("--reps", type=int, default=None,
                   help="replications for the re-scoring; default is the instance's own")
    args = p.parse_args()

    root = Path(__file__).parent
    module = importlib.import_module(f"bb.{args.benchmark}")
    instances_csv = args.instances or root / "models" / args.benchmark / "instances.csv"
    by_row = {i.row: i for i in read_instances(instances_csv)}

    cache: dict[int, object] = {}
    rows = []
    for sol_path in sorted(args.results_dir.glob("*_sol.yml")):
        row_text = sol_path.stem.partition("_")[0]
        configuration = true_configuration(sol_path)
        row = int(row_text)
        if row not in by_row:
            continue

        record = final_solution(sol_path)
        entry = {
            "problem": args.benchmark,
            "instance": Path(by_row[row].data_file).stem,
            "configuration": configuration,
            "row": row,
            "reported": None,
            "validated": None,
            "feasible": None,
            "note": "",
        }

        if record is None:
            entry["note"] = "no solution found"
            rows.append(entry)
            continue

        entry["reported"] = record["solution"].get("objective")
        x = module.solution_to_x(record["solution"])
        if x is None:
            entry["note"] = f"cannot decode solution: {sorted(record['solution'])}"
            rows.append(entry)
            continue

        if row not in cache:
            data = [
                instances_csv.parent / f if not f.is_absolute() else f
                for f in by_row[row].data_files
            ]
            cache[row] = rescored_instance(module, data, args.reps)
        instance = cache[row]

        entry["feasible"] = bool(instance.is_feasible(x))
        if entry["feasible"]:
            entry["validated"] = instance.evaluate(x)
        else:
            # Loud, because it means the model and the Problem disagree about the
            # feasible region -- which would invalidate the whole comparison.
            entry["note"] = "INFEASIBLE"
        rows.append(entry)

    with args.out_csv.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["problem"],
                                dialect="unix")
        writer.writeheader()
        writer.writerows(rows)

    infeasible = [r for r in rows if r["feasible"] is False]
    print(f"validated {len(rows)} runs -> {args.out_csv}")
    if infeasible:
        print(f"  {len(infeasible)} INFEASIBLE:")
        for r in infeasible:
            print(f"    {r['instance']} / {r['configuration']}")
    missing = [r for r in rows if r["note"] == "no solution found"]
    if missing:
        print(f"  {len(missing)} runs found no solution")


def demo() -> None:
    """Round-trip the decoders without needing a results directory."""
    import numpy as np

    for name in ("windfarm",):
        module = importlib.import_module(f"bb.{name}")
        instances = sorted((Path(__file__).parent / "models" / name).glob("*.json"))
        if not instances:
            print(f"{name}: no instances, skipped")
            continue
        instance = module.load([instances[0]])
        x = instance.random_solution(np.random.default_rng(0))
        assert module.solution_to_x({"x": x}) == list(x), name
        assert instance.is_feasible(x), name
    print("validate ok")


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 2 and sys.argv[1] == "--demo":
        demo()
    else:
        main()
