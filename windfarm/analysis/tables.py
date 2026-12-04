"""Turn collected results into the LaTeX tables the paper includes.

Reads the *validated* objectives, not the reported ones -- see validate.py for
why best-of-many on a noisy estimate cannot be compared across methods.

    uv run python -m analysis.tables windfarm validated.csv stats.csv --out paper/

Emits two files per benchmark:

  table_<b>_summary.tex   one row per configuration: how far off the best it
                          lands on average, how often it wins, what it spent
  table_<b>_detail.tex    one row per instance, one column per configuration

Gaps rather than raw objectives, because the benchmarks' objectives differ by
orders of magnitude and in direction, and a reader wants to know who won.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness import read_instances


def benchmark_sense(benchmark: str, instances_csv: Path) -> str:
    """"min" or "max", taken from the benchmark's own Problem rather than a table here."""
    module = importlib.import_module(f"bb.{benchmark}")
    first = read_instances(instances_csv)[0]
    data = [
        instances_csv.parent / f if not f.is_absolute() else f for f in first.data_files
    ]
    return module.load(data).sense


def provenance(benchmark: str) -> dict[str, str]:
    """Where each configuration came from, keyed by the name used in results.

    A summary table that does not say this is misleading in the direction that
    flatters us: a reader cannot tell that `baseline-greedy` is the benchmark
    suite's own solver while `baseline-ils` is something we wrote. The benchmark
    modules declare it in `SOURCE_METHODS` beside the implementations.
    """
    module = importlib.import_module(f"bb.{benchmark}")
    labels = {
        f"baseline-{name}": origin
        for name, origin in getattr(module, "SOURCE_METHODS", {}).items()
    }
    return labels


def label_source(configuration: str, source_methods: dict[str, str]) -> str:
    if configuration in source_methods:
        return source_methods[configuration]
    if configuration.startswith("mzn-"):
        return "ours (MiniZinc + blackbox)"
    return "ours (generic baseline)"


def add_gaps(df: pd.DataFrame, sense: str) -> pd.DataFrame:
    """Gap to the best validated objective for the same instance, in percent."""
    df = df[df.validated.notna()].copy()
    best = df.groupby("instance").validated.transform("max" if sense == "max" else "min")
    if sense == "max":
        df["gap"] = (best - df.validated) / best * 100
    else:
        df["gap"] = (df.validated - best) / best * 100
    df["is_best"] = df.gap < 1e-9
    return df


def summary(
    df: pd.DataFrame, stats: pd.DataFrame | None, source_methods: dict[str, str] | None = None
) -> pd.DataFrame:
    out = df.groupby("configuration").agg(
        instances=("instance", "nunique"),
        mean_gap=("gap", "mean"),
        max_gap=("gap", "max"),
        wins=("is_best", "sum"),
    )
    if stats is not None and not stats.empty:
        # Evaluation count, not just time: a wall-clock comparison across host
        # languages invites the objection that we are timing Python.
        cols = [c for c in ("blackbox_evals", "blackbox_calls", "simulations", "time")
                if c in stats.columns]
        if cols:
            out = out.join(stats.groupby("configuration")[cols].median(numeric_only=True))
    if source_methods is not None:
        out.insert(0, "from", [label_source(c, source_methods) for c in out.index])
    return out.sort_values("mean_gap")


def write_latex(df: pd.DataFrame, path: Path, caption: str, float_format: str = "%.2f") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        df.to_latex(caption=caption, float_format=float_format, na_rep="--", escape=True)
    )
    print(f"wrote {path}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("benchmark")
    p.add_argument("validated_csv", type=Path)
    p.add_argument("stats_csv", type=Path, nargs="?", default=None)
    p.add_argument("--instances", type=Path, default=None)
    p.add_argument("--out", type=Path, default=Path("paper"))
    args = p.parse_args()

    root = Path(__file__).resolve().parent.parent
    instances_csv = args.instances or root / "models" / args.benchmark / "instances.csv"
    sense = benchmark_sense(args.benchmark, instances_csv)

    validated = pd.read_csv(args.validated_csv)
    if validated.empty:
        raise SystemExit(f"{args.validated_csv} has no rows")
    infeasible = validated[validated.feasible == False]
    if not infeasible.empty:
        # Never quietly average over these: an infeasible reported solution means
        # the model and the Problem disagree about the feasible region.
        print(f"WARNING: {len(infeasible)} infeasible solutions, excluded from the tables:")
        for _, r in infeasible.iterrows():
            print(f"  {r['instance']} / {r['configuration']}")

    # A table with only one family in it looks like the other family lost, when
    # in fact it was never run. `mzn` and `baselines` are separate bench.py
    # commands, so having one and not the other is an easy state to end up in.
    families = {
        "MiniZinc": validated.configuration.str.startswith("mzn-").any(),
        "baseline": validated.configuration.str.startswith("baseline-").any(),
    }
    for name, present in families.items():
        if not present:
            missing = "baselines" if name == "baseline" else "mzn"
            print(
                f"WARNING: no {name} runs in {args.validated_csv}. The tables below "
                f"compare {args.benchmark} against nothing.\n"
                f"         Run: uv run python bench.py {args.benchmark} {missing}"
            )

    stats = pd.read_csv(args.stats_csv) if args.stats_csv else None
    df = add_gaps(validated, sense)
    origins = provenance(args.benchmark)

    write_latex(
        summary(df, stats, origins), args.out / f"table_{args.benchmark}_summary.tex",
        caption=(f"{args.benchmark}: gap to the best validated objective per instance "
                 f"(percent, lower is better; objective is a {sense}imisation)."),
    )

    detail = df.pivot_table(index="instance", columns="configuration", values="validated")
    write_latex(
        detail, args.out / f"table_{args.benchmark}_detail.tex",
        caption=f"{args.benchmark}: validated objective per instance and configuration.",
        float_format="%.0f",
    )

    print()
    print(summary(df, stats, origins).to_string())


if __name__ == "__main__":
    main()
