#!/usr/bin/env python3
"""Extract one experiment's HiGHS runs into a common table.

    uv run python highs-blackbox/extract.py relu --name highs

Each experiment's own analysis.py loads the raw results, so its validator,
model keys and stderr parsing apply unchanged. Experiments share module
names (bench, validate, analysis), so each is extracted in a process of its
own; analysis.py runs this script once per experiment.

The table has one row per HiGHS run, with the experiment's model key and the
model's kind, taken from the experiment's bench.py: a model that
`highs-noreason` runs is a bounds blackbox, one that `highs-allreason` runs a
value blackbox (both ablations flip the default explanations of one kind),
and the others are plain models. It goes to
highs-blackbox/results/<name>/<experiment>.csv.
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "highs-blackbox" / "results"

# The experiments with a HiGHS run set, in the order of the top-level README.
EXPERIMENTS = [
    "windfarm",
    "transitions",
    "relu",
    "energy",
    "packing",
    "dispersion",
    "queueing",
    "lp-relaxation",
    "planning-scheduling",
]

COLUMNS = [
    "experiment",
    "problem",
    "model_key",
    "kind",
    "configuration",
    "run_set",
    "limit_s",
    "method",
    "status",
    "outcome",
    "objective",
    "time_s",
    "nodes",
    "peak_rss_mb",
    "valid",
    "invalid_reason",
    "optimum_conflict",
]


def load_module(experiment: str, name: str):
    """The experiment's module `name`, imported as its own scripts import it."""
    here = ROOT / experiment
    for path in (str(ROOT), str(here)):
        if path not in sys.path:
            sys.path.insert(0, path)
    if experiment.isidentifier():
        return importlib.import_module(f"{experiment}.{name}")
    spec = importlib.util.spec_from_file_location(name, here / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def kinds(bench) -> dict[str, str]:
    """Model key -> plain, bounds or value, from the HiGHS cells of bench.py."""
    # Dispersion calls its cells formulations.
    cells = getattr(bench, "HIGHS_CELLS", None) or getattr(bench, "HIGHS_FORMULATIONS", {})
    # Transitions keys its cells by family first.
    if cells and all(isinstance(v, dict) for v in cells.values()):
        merged: dict[str, set[str]] = {}
        for family in cells.values():
            for config, models in family.items():
                merged.setdefault(config, set()).update(models)
        cells = merged
    # Packing lists (instance, model) pairs.
    cells = {c: {m[1] if isinstance(m, tuple) else m for m in ms} for c, ms in cells.items()}
    out = {m: "plain" for m in cells.get("highs", [])}
    out |= {m: "bounds" for m in cells.get("highs-noreason", [])}
    out |= {m: "value" for m in cells.get("highs-allreason", [])}
    return out


def load_runs(experiment: str, name: str) -> tuple[pd.DataFrame, dict[str, str]]:
    analysis = load_module(experiment, "analysis")
    bench = load_module(experiment, "bench")
    if experiment in ("relu", "energy", "packing", "transitions"):
        table = analysis.load(bench.RESULTS / name, imported=None)
    elif experiment == "queueing":
        table = analysis.load(name, "highs")
    elif experiment == "lp-relaxation":
        table = analysis.load([name])
    elif experiment == "dispersion":
        table = analysis.load([name], imported=False, run_set=bench.HIGHS_RUN_SET)
    elif experiment == "planning-scheduling":
        reference = load_module(experiment, "reference")
        table = analysis.load([name], reference.optima(reference.OUT))
    else:
        raise SystemExit(f"no loader for {experiment}")
    return table, kinds(bench)


def load_windfarm(name: str) -> tuple[pd.DataFrame, dict[str, str]]:
    """Windfarm runs through mzn-bench directly, without the common harness."""
    from ruamel.yaml import YAML

    yaml = YAML(typ="safe")
    results = ROOT / "windfarm" / "results" / f"windfarm-{name}"
    rows = []
    for stats_path in sorted(results.glob("*_stats.yml")):
        stats = yaml.load(stats_path.read_text()) or {}
        config = stats.get("configuration") or stats_path.stem.split("_")[1]
        status = stats.get("status", "MISSING")
        rows.append(
            {
                # Every run's problem is `windfarm`; the instance is its data file.
                "problem": Path(stats["data_file"]).stem
                if stats.get("data_file")
                else stats_path.stem.split("_")[0],
                "model_key": "bb",
                "configuration": config.removeprefix("mzn-"),
                # The stats do not record the limit: windfarm/bench.py's default --timeout.
                "limit_s": 900,
                "status": status,
                "method": stats.get("method"),
                "objective": stats.get("objective"),
                "time_s": stats.get("time"),
                "nodes": stats.get("nodes"),
                "outcome": "solved" if status == "OPTIMAL_SOLUTION" else "limit",
            }
        )
    return pd.DataFrame(rows), {"bb": "value"}


def extract(experiment: str, name: str) -> pd.DataFrame:
    if experiment == "windfarm":
        table, kind = load_windfarm(name)
    else:
        table, kind = load_runs(experiment, name)
    if table.empty:
        return pd.DataFrame(columns=COLUMNS)
    table = table[table["configuration"].astype(str).str.startswith("highs")].copy()
    table["experiment"] = experiment
    table["kind"] = table["model_key"].map(kind)
    for col in COLUMNS:
        if col not in table.columns:
            table[col] = math.nan
    return table[COLUMNS].reset_index(drop=True)


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("experiment", choices=EXPERIMENTS)
    p.add_argument("--name", default="highs", help="the run name under each results/")
    args = p.parse_args()
    table = extract(args.experiment, args.name)
    out = OUT / args.name / f"{args.experiment}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(out, index=False)
    print(f"{args.experiment}: {len(table)} runs -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
