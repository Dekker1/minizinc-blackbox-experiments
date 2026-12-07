#!/usr/bin/env python3
"""Run the LP-relaxation experiment, locally or on SLURM.

    uv run python lp-relaxation/bench.py final --name final --slurm
    uv run python lp-relaxation/bench.py final-highs --name final-highs --slurm
    uv run python lp-relaxation/bench.py highs --name prelim --slurm
    uv run python lp-relaxation/bench.py main --name prelim --sets cb1 --settings gecode
    uv run python lp-relaxation/bench.py final --name try --dry-run

Run `instances/published.py prepare` first. A model key names a model and
its variant (MODELS); a configuration is a solver with fixed or free search
(SETTINGS).

- `main`, the preliminary run set: every configuration but HiGHS's on
  `plain` and `rootcut` (the plain models without and with the root cut)
  and `lp` and `lp-noroot` (the blackbox with reduced-cost fixing and a
  warm start, with and without the root cut). `lp-noroot` against `plain`
  and `lp` against `rootcut` are the like-for-like pairs. The limit is
  180 s.
- `final`, the final grid: the instances of `in_final`, a subset of each
  set, and in each configuration the plain and the blackbox model of
  FINAL_MODELS for the instance's problem, at 300 s. It writes the run set
  `main`, which analysis.py reads like the preliminary one. --models and
  --time-limit do not apply to it.
- `highs`, a preliminary run set of HiGHS alone: the HiGHS configurations
  on the models in HIGHS_CELLS, which are those of `main`, at 180 s.
- `final-highs`, the optional HiGHS part of the final grid, a job set of
  its own under its own run name: the run set `highs`, so that analysis.py
  and highs-blackbox/analysis.py read it, with the locked HiGHS variants of
  HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at 300 s. --models
  and --time-limit do not apply to it.

HiGHS ignores search annotations, so it has one configuration, `highs`,
which runs only in the run set `highs`, and is not in the final grid.
HiGHS solves an LP relaxation of its own at every node, so the blackbox,
which calls the same HiGHS library, is partly redundant with it; how much
it still adds is the question. `highs` explains the blackbox's bounds to
its conflict analysis from the reason blueprint; `highs-noreason` is the
ablation without explanations (MZN_MIP_BLACKBOX_REASONS, see
highs-blackbox/README.md).

`lp-bound` (the LP bound only) and `lp-cold` (every call starts from
scratch) are in no run set. The cross-check runs them, and analysis.py
needs them to read the preliminary ablation runs.

Every model with the blackbox has the search annotations of its plain
model; free search lets the solver ignore them. The instances are those of
`--sets` (default: all) with at most MAX_COLUMNS LP columns, since the
blackbox's reason blueprint has about 4 n^2 entries for n columns and
compiling it takes 74 s and 1.9 GB at n = 1000 (README.md). Limits include
compilation.

Raw results go to lp-relaxation/results/<name>/<run set>/<configuration>/.
analysis.py reads them. With --slurm, set BB_SLURM_PARTITION and/or
BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
VARIANTS_DIR = MODELS_DIR / "variants"
INSTANCES_DIR = HERE / "instances"
RESULTS = HERE / "results"

sys.path.insert(0, str(INSTANCES_DIR))
import lpstats
import published

MEM_CAP_MB = 8_000
TIMEOUT_S = 180
FINAL_TIMEOUT_S = 300
MAX_COLUMNS = 1000


@dataclass(frozen=True)
class Model:
    """A model key: the blackbox add-on or not, and the variant data files."""

    lp: bool
    variants: tuple[str, ...]
    description: str


MODELS = {
    "plain": Model(False, (), "plain model"),
    "rootcut": Model(False, ("rootcut",), "plain model with the root cut"),
    "lp": Model(True, ("rootcut",), "root cut and LP: reduced-cost fixing, warm start"),
    "lp-noroot": Model(True, (), "LP: reduced-cost fixing, warm start, no root cut"),
    "lp-bound": Model(True, ("rootcut", "bound"), "root cut and LP: bound only, warm start"),
    "lp-cold": Model(True, ("rootcut", "cold"), "root cut and LP: reduced-cost fixing, cold"),
}
RUN_SETS = {
    "main": ["plain", "rootcut", "lp", "lp-noroot"],
    "highs": ["plain", "rootcut", "lp", "lp-noroot"],
}


@dataclass(frozen=True)
class Setting:
    """A solver with fixed or free search."""

    solver: str
    free: bool = False
    env: dict = field(default_factory=dict)


SETTINGS = {
    # No gecode-free: Gecode 6.6.2 accepts -f and ignores it, so it would
    # repeat gecode.
    "gecode": Setting(solvers.GECODE),
    "chuffed": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub": Setting(solvers.HUUB),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat": Setting(solvers.CPSAT),
    "cpsat-free": Setting(solvers.CPSAT, free=True),
    "highs": Setting(solvers.HIGHS),
    "highs-noreason": Setting(solvers.HIGHS, env={"MZN_MIP_BLACKBOX_REASONS": "none"}),
}

# The models each HiGHS configuration runs in `highs`. `highs` runs both
# plain models, since which one a MIP solver does best on is its own
# question, and both blackbox models. The blackbox is a bounds blackbox,
# which HiGHS explains by default; the ablation runs it without
# explanations. There is no value blackbox, so no ablation that explains
# one.
HIGHS_CELLS = {
    "highs": RUN_SETS["highs"],
    "highs-noreason": ["lp", "lp-noroot"],
}


def prelim_cells(run_set: str) -> dict[str, list[str]]:
    """The model keys each configuration runs in a preliminary run set."""
    if run_set == "highs":
        return HIGHS_CELLS
    return {s: RUN_SETS[run_set] for s, v in SETTINGS.items() if v.solver != solvers.HIGHS}


# The final grid's variants: configuration -> problem -> (plain key, blackbox key).
# Chosen by analysis.py's best variant (instances proved, then mean PAR2) on the
# preliminary 15 s runs: cb1 for the knapsack (mkp), gap9 to gap12 for GAP. The
# configurations those runs left out take the choice of the same solver's other
# search setting.
FINAL_MODELS = {
    # mkp: rootcut 27 against plain 0; lp and lp-noroot 28 each, lp on PAR2 (6.3 s
    # against 7.0). gap: rootcut 4 against plain 3; lp and lp-noroot 5 each, lp on
    # PAR2 by a hair (24.08 s each).
    "gecode": {"mkp": ("rootcut", "lp"), "gap": ("rootcut", "lp")},
    # mkp: rootcut 12 against plain 0; lp and lp-noroot 28 each, lp on PAR2 (6.57 s
    # against 6.62). gap: not run, as chuffed-free.
    "chuffed": {"mkp": ("rootcut", "lp"), "gap": ("rootcut", "lp")},
    # mkp: rootcut 15 against plain 0; lp 26 against lp-noroot 22. gap: rootcut 6
    # against plain 4; lp 8 against lp-noroot 6.
    "chuffed-free": {"mkp": ("rootcut", "lp"), "gap": ("rootcut", "lp")},
    # Not run: as huub-free.
    "huub": {"mkp": ("rootcut", "lp"), "gap": ("rootcut", "lp")},
    # mkp: rootcut 2 against plain 0; lp 25 against lp-noroot 24. gap: rootcut 7
    # against plain 3; lp 6 against lp-noroot 5.
    "huub-free": {"mkp": ("rootcut", "lp"), "gap": ("rootcut", "lp")},
    # Not run: as cpsat-free.
    "cpsat": {"mkp": ("rootcut", "lp-noroot"), "gap": ("rootcut", "lp")},
    # mkp: rootcut and plain 27 each, rootcut on PAR2 (7.6 s against 7.7); lp-noroot
    # 12 against lp 11. gap: rootcut and plain 20 each, rootcut on PAR2 (1.10 s
    # against 1.14); lp 14 against lp-noroot 12.
    "cpsat-free": {"mkp": ("rootcut", "lp-noroot"), "gap": ("rootcut", "lp")},
}


# The final grid's instances, a subset of the grid that keeps each set's range:
# - cb1 to cb9: Chu and Beasley built each set as three tightness ratios (0.25,
#   0.5, 0.75) of ten instances, so the first instance of each ratio;
# - gap1 to gap12: each set is five instances of one size, so the first;
# - mknap2: the first and the last instance of each family, which spans its
#   sizes (weing and weish grow with the index);
# - mknap1 and gapa to gapd: every instance under the column cap.
FINAL_CB_SUFFIXES = ("-01", "-11", "-21")
FINAL_MKNAP2 = {"sento1", "sento2", "weing1", "weing8", "weish01", "weish30", "pb1", "pb7",
                "hp1", "hp2"}  # fmt: skip


def in_final(q: dict) -> bool:
    """Whether instance q is in the final grid."""
    s, name = q["set"], q["name"]
    if s.startswith("cb"):
        return name.endswith(FINAL_CB_SUFFIXES)
    if s == "mknap2":
        return name in FINAL_MKNAP2
    if s[3:].isdigit():  # gap1 to gap12
        return name.endswith("-1")
    return True


def final_grid(grid: list[dict]) -> dict[str, dict[str, list[tuple[dict, str]]]]:
    """The final grid: run set -> configuration -> (instance, model key) cells."""
    return {
        "main": {
            s: [(q, k) for q in grid for k in FINAL_MODELS[s][q["problem"]]] for s in FINAL_MODELS
        }
    }


# The HiGHS final grid's locked variants, as (setting, model key): a token
# pair, without the ablation without explanations. From the preliminary highs
# run set (60 s, cb1 and gap9 to gap12, on a machine shared with other runs,
# highs-blackbox/README.md), by the analysis's rule. Plain: plain proves all
# 50 (mean PAR2 5.6 s). Blackbox: lp-noroot proves 47 and lp 46. On the 47
# that both prove, plain is 5.5 times faster (time ratio 0.18) with about half
# the nodes. plain against lp-noroot is also the like-for-like pair.
HIGHS_FINAL = [("highs", "plain"), ("highs", "lp-noroot")]

# Final-grid instances, two per problem, from easy to out of reach for HiGHS
# (local times at 60 s, plain against lp-noroot): gap9-1, easy for both (1.7 s
# against 8.4 s); cb1-01, where the blackbox was slowest among the final
# grid's cb1 instances (9.3 s against 49.4 s); gap12-1, where it was slowest
# of all and furthest behind plain (1.8 s against 53.3 s); and cb9-01, a
# 500-item, 30-constraint Chu and Beasley instance, the largest kind, with no
# local run.
HIGHS_FINAL_INSTANCES = ["gap9-1", "cb1-01", "gap12-1", "cb9-01"]


def final_highs_grid(grid: list[dict]) -> dict[str, dict[str, list[tuple[dict, str]]]]:
    """The HiGHS final grid: run set -> configuration -> (instance, model key) cells."""
    cells: dict[str, list[tuple[dict, str]]] = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((q, key) for q in grid)
    return {"highs": cells}


# (instance, model key, configuration): what is known about the crash. A
# known crash is never skipped: it runs, and the cross-check prints whether
# it crashed again.
KNOWN_CRASHES: dict[tuple[str, str, str], str] = {}


def columns(p: dict) -> int:
    """The number of LP columns of an instance."""
    if p["problem"] == "mkp":
        return len(p["profit"])
    return len(p["capacity"]) * len(p["value"][0])


def grid_instances(sets: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """(instances in the grid, instances left out for their size), in file order."""
    chosen = [p for p in published.problems() if sets is None or p["set"] in sets]
    return (
        [p for p in chosen if columns(p) <= MAX_COLUMNS],
        [p for p in chosen if columns(p) > MAX_COLUMNS],
    )


def base_model(p: dict) -> str:
    if p["problem"] == "mkp":
        return "mkp.mzn"
    return "gap-max.mzn" if p["maximise"] else "gap-min.mzn"


def model_files(p: dict, key: str) -> str:
    """The model files of a cell, joined with ':'."""
    files = [MODELS_DIR / base_model(p)]
    if MODELS[key].lp:
        files.append(MODELS_DIR / ("mkp-lp.mzn" if p["problem"] == "mkp" else "gap-lp.mzn"))
    return ":".join(str(f) for f in files)


def data_files(instance: Path, key: str) -> str:
    """The data files of a cell, joined with ':': the instance, then the variants."""
    files = [instance, *(VARIANTS_DIR / f"{v}.dzn" for v in MODELS[key].variants)]
    return ":".join(str(f) for f in files)


def model_key(model_field: str, data_field: str) -> str:
    """The MODELS key of an instance row's model and data_file columns."""
    lp = any(Path(f).name.endswith("-lp.mzn") for f in model_field.split(":"))
    variants = tuple(
        Path(f).stem for f in data_field.split(":") if Path(f).parent.name == "variants"
    )
    for key, m in MODELS.items():
        if m.lp == lp and m.variants == variants:
            return key
    raise KeyError(f"no model key for {model_field} with {data_field}")


def write_instance_list(rows: list[tuple[dict, str]], path: Path, directory=None) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for p, key in rows:
            dzn = (
                published.path_of(p["name"])
                if directory is None
                else Path(directory) / f"{p['name']}.dzn"
            )
            w.writerow([p["name"], model_files(p, key), data_files(dzn, key)])


def configuration(name: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    # The library prints its call counters at exit (lpstats.py).
    env = {**lpstats.ENV, **s.env}
    solver = solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=env)
    return Configuration(name=name, solver=solver, free_search=s.free)


def run(
    todo: dict[str, list[tuple[dict, str]]],
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    timeout_s: int = TIMEOUT_S,
    directory=None,
    run_set: str = "main",
) -> None:
    """One mzn-bench run per configuration, in out_dir/<configuration>/."""
    for setting, rows in todo.items():
        run_dir = out_dir / setting
        instances = run_dir / "instances.csv"
        write_instance_list(rows, instances, directory)
        print(f"==> {run_set}/{setting}: {len(rows)} runs, {timeout_s} s")
        bench.run(
            instances=instances,
            base=HERE,
            configurations=[configuration(setting, run_dir)],
            out_dir=run_dir,
            timeout=timedelta(seconds=timeout_s),
            job_name=f"lp-relaxation-{run_set}-{setting}",
            mem_cap_mb=MEM_CAP_MB,
            slurm=slurm,
            jobs=jobs,
            dry_run=dry_run,
            extra={"run_set": run_set, "timeout_s": timeout_s},
        )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("run_set", choices=[*sorted(RUN_SETS), "final", "final-highs"])
    p.add_argument("--sets", nargs="+", help="instance sets (default: all), e.g. cb1 gap1 gapa")
    p.add_argument("--instances", nargs="+", help="only these instances, e.g. cb1-01")
    p.add_argument("--settings", nargs="+", choices=sorted(SETTINGS), help="default: the run set's")
    p.add_argument("--models", nargs="+", choices=sorted(MODELS), help="default: the run set's")
    p.add_argument("--time-limit", type=int, help="seconds (default 180; not with final)")
    bench.add_run_arguments(p)
    args = p.parse_args()

    grid, left_out = grid_instances(args.sets)
    if args.run_set == "final":
        grid = [q for q in grid if in_final(q)]
    if args.run_set == "final-highs":
        grid = [q for q in grid if in_final(q) and q["name"] in HIGHS_FINAL_INSTANCES]
    if args.instances:
        grid = [q for q in grid if q["name"] in args.instances]
    missing = [q["name"] for q in grid if not published.path_of(q["name"]).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} instances missing: run instances/published.py prepare")
    if left_out:
        print(f"left out ({len(left_out)} instances over {MAX_COLUMNS} LP columns): ", end="")
        print(" ".join(q["name"] for q in left_out))
    if args.run_set == "final":
        if args.models or args.time_limit:
            p.error("the final grid's models and limit are fixed (FINAL_MODELS)")
        sets = final_grid(grid)
        timeout_s = FINAL_TIMEOUT_S
    elif args.run_set == "final-highs":
        if args.models or args.time_limit:
            p.error("the HiGHS final grid's models and limit are fixed (HIGHS_FINAL)")
        sets = final_highs_grid(grid)
        timeout_s = FINAL_TIMEOUT_S
    else:
        sets = {
            args.run_set: {
                s: [(q, k) for q in grid for k in (args.models or ks)]
                for s, ks in prelim_cells(args.run_set).items()
            }
        }
        timeout_s = args.time_limit or TIMEOUT_S
    for name, cells in sets.items():
        todo = {s: rows for s, rows in cells.items() if not args.settings or s in args.settings}
        run(
            todo,
            RESULTS / args.name / name,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
            timeout_s=timeout_s,
            run_set=name,
        )


if __name__ == "__main__":
    main()
