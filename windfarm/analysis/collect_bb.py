"""Fold blackbox evaluation counts back into the statistics CSV.

The counts are the cost currency the paper reports against, and they are the one
number mzn-bench cannot collect: the blackbox is a subprocess of the solver, so
its stderr is discarded and its state dies with it. `bb/protocol.py` writes them
to `results/<benchmark>/bbstats/bbstats_<task>_<pid>.json` instead.

Recovering which run a file belongs to is exactly mzn-bench's own indexing:

    task_id - 1 = (row - 1) * n_configurations + configuration_index

with rows numbered from the first data line of instances.csv. Several files can
share a task when the solver runs blackboxes in parallel workers, so they are
summed.

    uv run python -m analysis.collect_bb results/windfarm stats.csv
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def load_counters(results_dir: Path, configurations: list[str], n_rows: int) -> pd.DataFrame:
    """One row per (row, configuration) with the summed counters."""
    records: dict[tuple[int, str], dict] = {}
    for path in sorted((results_dir / "bbstats").glob("bbstats_*.json")):
        blob = json.loads(path.read_text())
        task = blob.get("task")
        if task == "local" or task is None:
            # Only produced when mzn-bench is bypassed (a bare `minizinc` call).
            # There is no way to say which run it belongs to, so skip it rather
            # than attribute it to the wrong one.
            continue
        index = int(task) - 1
        row, config_index = divmod(index, len(configurations))
        row += 1
        if row > n_rows or config_index >= len(configurations):
            continue
        key = (row, configurations[config_index])
        entry = records.setdefault(key, {"blackbox_calls": 0, "blackbox_seconds": 0.0})
        entry["blackbox_calls"] += blob.get("calls", 0)
        entry["blackbox_seconds"] += blob.get("eval_seconds", 0.0)
        if "simulations" in blob:
            entry["simulations"] = entry.get("simulations", 0) + blob["simulations"]

    return pd.DataFrame(
        [{"row": r, "configuration": c, **v} for (r, c), v in records.items()]
    )


def diagnose_missing_counters(results_dir: Path) -> str:
    """Say *why* no counters were attributed, since the causes need different fixes."""
    bbstats = results_dir / "bbstats"
    if not bbstats.exists():
        return (
            f"{bbstats} does not exist.\n"
            "  The blackbox writes counters only when BB_STATS_DIR is set in its\n"
            "  environment, which bench.py sets before scheduling the MiniZinc runs.\n"
            "  A directory that was never created means no blackbox process ever\n"
            "  started -- check a *_stats.yml for a MiniZinc run: a solver that died\n"
            "  before its first propagation leaves status=ERROR and an 'error' field."
        )
    files = list(bbstats.glob("bbstats_*.json"))
    if not files:
        return f"{bbstats} exists but is empty."
    tasks = set()
    for path in files:
        try:
            tasks.add(json.loads(path.read_text()).get("task"))
        except (OSError, json.JSONDecodeError):
            tasks.add("unreadable")
    if tasks <= {"local", None}:
        return (
            f"{len(files)} counter files in {bbstats}, but all are labelled 'local'.\n"
            "  That label means SLURM_ARRAY_TASK_ID was absent when the blackbox ran,\n"
            "  so there is no way to say which (instance, configuration) each belongs\n"
            "  to. It happens when a model is run through a bare `minizinc` call\n"
            "  rather than through bench.py."
        )
    return (
        f"{len(files)} counter files in {bbstats} with task ids {sorted(tasks)}, "
        "but none mapped onto a (row, configuration) pair.\n"
        "  That points at a mismatch between the instance list used here and the one\n"
        "  actually submitted -- check that --instances is results/<b>/instances-submitted.csv."
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("results_dir", type=Path)
    p.add_argument("stats_csv", type=Path, help="output of `mzn-bench collect-statistics`")
    p.add_argument("--instances", type=Path, required=True, help="the instances.csv that was run")
    p.add_argument("--benchmark", required=True)
    args = p.parse_args()

    # Both orderings have to come from the same places mzn-bench took them from:
    # rows in instances.csv order, configurations in the order bench.py builds
    # them. Sorting either one silently attributes counters to the wrong run.
    from bench import mzn_configurations
    from harness import read_instances

    configurations = [c.name for c in mzn_configurations(args.benchmark)]
    instances = read_instances(args.instances)
    row_of = {str(i.data_file): i.row for i in instances}

    stats = pd.read_csv(args.stats_csv)
    counters = load_counters(args.results_dir, configurations, len(instances))

    stats["row"] = stats.data_file.map(row_of)
    if counters.empty:
        # Not fatal. These counters are one supplementary column; the objectives,
        # the validated re-scoring and the figures do not depend on them, and
        # killing the pipeline here would throw all of that away too. Warn loudly
        # and carry on -- the MiniZinc rows simply get no call counts.
        print(f"WARNING: no blackbox counters attributed for {args.benchmark}.")
        print("  " + diagnose_missing_counters(args.results_dir).replace("\n", "\n  "))
        print("  Continuing: MiniZinc rows will have no blackbox_calls/simulations.")
        merged = stats
    else:
        merged = stats.merge(
            counters, on=["row", "configuration"], how="left", suffixes=("", "_bb")
        )

        # The two sides record the same quantities under different names, and the
        # merge suffixes anything that clashes. Left alone, MiniZinc's simulation
        # counts sit in `simulations_bb` while `simulations` shows NaN for exactly
        # those rows, and any table grouping by configuration silently drops them.
        for column in [c for c in merged.columns if c.endswith("_bb")]:
            base = column[: -len("_bb")]
            merged[base] = merged[base].combine_first(merged[column])
            merged = merged.drop(columns=column)

    # Baselines count their own oracle calls as `blackbox_evals`; the counters
    # written by the blackbox call it `blackbox_calls`. One column, so a table can
    # compare a solver against a metaheuristic without special-casing either.
    if "blackbox_evals" in merged.columns:
        merged["blackbox_calls"] = merged.get(
            "blackbox_calls", pd.Series(index=merged.index, dtype=float)
        ).combine_first(merged["blackbox_evals"])
        merged = merged.drop(columns="blackbox_evals")

    merged.to_csv(args.stats_csv, index=False)
    if not counters.empty:
        print(f"attributed {len(counters)} runs of blackbox counters into {args.stats_csv}")


if __name__ == "__main__":
    main()
