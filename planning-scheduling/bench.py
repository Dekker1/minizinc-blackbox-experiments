#!/usr/bin/env python3
"""Run the planning and scheduling experiment, locally or on SLURM.

    uv run python planning-scheduling/bench.py final --name final --slurm
    uv run python planning-scheduling/bench.py final-highs --name final-highs --slurm
    uv run python planning-scheduling/bench.py highs --name prelim --slurm
    uv run python planning-scheduling/bench.py main --name try --sets main --settings chuffed
    uv run python planning-scheduling/bench.py main --name try --dry-run

Run `instances/hooker.py prepare` first, and `reference.py` on the same
instances before the analysis. A model key names a model and its variant
(MODELS); a configuration is a solver with fixed or free search (SETTINGS).
The three preliminary run sets:

- `main`: every configuration of the grid (GRID_SETTINGS) on `plain` and
  `rootcut` (the plain model without and with the root cut) and `lp` and
  `lp-rootcut` (the LP blackbox with reduced-cost fixing and a warm start,
  without and with the root cut). `lp` against `plain` and `lp-rootcut`
  against `rootcut` are the like-for-like pairs.
- `ablation`: the same configurations on `lp-bound` (the LP bound only, no
  reduced-cost fixing) and `lp-cold` (every LP from scratch), each against
  `lp` of `main`.
- `highs`: the HiGHS configurations on the models in HIGHS_CELLS, which
  are those of `main`.

`final` is the final grid, at FINAL_TIMEOUT_S: the run set `main` with
only the plain and the blackbox model locked per configuration
(FINAL_MODELS), and `ablation` against the locked blackbox, laid out as
the preliminary run sets so that analysis.py reads them unchanged.

`final-highs` is the optional HiGHS part of the final grid, a job set of its
own under its own run name: the run set `highs`, so that analysis.py and
highs-blackbox/analysis.py read it, with the locked HiGHS variants of
HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at FINAL_TIMEOUT_S.
It takes no --sets, --instances, --models or --time-limit.

The blackbox model has the plain model's search annotations; free search
lets the solver ignore them. Every configuration gets the random seed SEED
(-r), so that Chuffed's free search, which otherwise draws a new seed on
every run, gives the same run twice. The `gecode` configuration uses the
`jobs` search for every model (models/search/jobs.dzn), since Gecode finds
no solution at all with the default search on most instances (README.md);
`gecode-assign` keeps the default search and is run by the cross-check.

HiGHS ignores search annotations, so it has one configuration, `highs`,
which runs only in the run set `highs` and is not in the grid or the
final grid. The linear library decomposes each `cumulative` for it. HiGHS
solves an LP relaxation of its own at every node, so the blackbox, which
calls the same HiGHS library, is partly redundant with it. `highs`
explains the blackbox's bounds to its conflict analysis from the reason
blueprint; `highs-noreason` is the ablation without explanations
(MZN_MIP_BLACKBOX_REASONS, see highs-blackbox/README.md).

Instance sets (SETS): `main` (the prototype's main instances), `e35j7`,
`e40j8` and `e45j9` (all five instances of each size), `crosscheck` (the
small instances of crosscheck.py) and `all` (every instance). The default
is main, e35j7, e40j8 and e45j9: 20 instances. The limit is 180 s (300 s
in the final grid), compilation included, single-threaded, with an 8 GB
cap.

Raw results go to planning-scheduling/results/<name>/<run set>/<configuration>/.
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
SEARCH_DIR = MODELS_DIR / "search"
INSTANCES_DIR = HERE / "instances"
RESULTS = HERE / "results"

sys.path.insert(0, str(INSTANCES_DIR))
import hooker
import lpstats

MEM_CAP_MB = 8_000
TIMEOUT_S = 180
FINAL_TIMEOUT_S = 300
SEED = 1


@dataclass(frozen=True)
class Model:
    """A model key: the blackbox or not, the root cut or not, and the variant data files."""

    lp: bool
    root_cut: bool
    variants: tuple[str, ...]
    description: str


MODELS = {
    "plain": Model(False, False, (), "plain model"),
    "rootcut": Model(False, True, (), "plain model with the root cut"),
    "lp": Model(True, False, (), "LP: reduced-cost fixing, warm start"),
    "lp-rootcut": Model(True, True, (), "root cut and LP: reduced-cost fixing, warm start"),
    "lp-bound": Model(True, False, ("bound",), "LP: bound only, warm start"),
    "lp-cold": Model(True, False, ("cold",), "LP: reduced-cost fixing, cold start"),
}
RUN_SETS = {
    "main": ["plain", "rootcut", "lp", "lp-rootcut"],
    "ablation": ["lp-bound", "lp-cold"],
    "highs": ["plain", "rootcut", "lp", "lp-rootcut"],
}


@dataclass(frozen=True)
class Setting:
    """A solver with fixed or free search, and the search data files of its models."""

    solver: str
    free: bool = False
    search: tuple[str, ...] = ()
    env: dict = field(default_factory=dict)


SETTINGS = {
    # No gecode-free: Gecode 6.6.2 accepts -f and ignores it, so it would
    # repeat gecode.
    "gecode": Setting(solvers.GECODE, search=("jobs",)),
    "chuffed": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub": Setting(solvers.HUUB),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat": Setting(solvers.CPSAT),
    "cpsat-free": Setting(solvers.CPSAT, free=True),
    # The default search under Gecode: in the cross-check only (see above).
    "gecode-assign": Setting(solvers.GECODE),
    "highs": Setting(solvers.HIGHS),
    "highs-noreason": Setting(solvers.HIGHS, env={"MZN_MIP_BLACKBOX_REASONS": "none"}),
}
GRID_SETTINGS = [
    s for s, v in SETTINGS.items() if s != "gecode-assign" and v.solver != solvers.HIGHS
]

# The models each HiGHS configuration runs in `highs`. `highs` runs both
# plain models, since which one a MIP solver does best on is its own
# question, and both blackbox models. The blackbox is a bounds blackbox,
# which HiGHS explains by default; the ablation runs it without
# explanations. There is no value blackbox, so no ablation that explains
# one.
HIGHS_CELLS = {
    "highs": RUN_SETS["highs"],
    "highs-noreason": ["lp", "lp-rootcut"],
}

# The prototype's instance lists (blackbox-showcases/14-planning-scheduling/results).
CROSSCHECK = [
    "c10j2m1", "c10j2m2", "c10j3m1", "c10j4m1", "de10j3m1", "de10j3m2",
    "df14j3m1", "df14j3m2", "e10j2m1", "e10j2m2",
]  # fmt: skip
MAIN = [
    "c24j3m1", "de24j3m1", "df26j3m1", "e30j6m1", "e35j7m1", "e40j8m1", "e45j9m1", "e50j10m1",
]  # fmt: skip
SETS = {
    "main": MAIN,
    "e35j7": [f"e35j7m{k}" for k in range(1, 6)],
    "e40j8": [f"e40j8m{k}" for k in range(1, 6)],
    "e45j9": [f"e45j9m{k}" for k in range(1, 6)],
    "crosscheck": CROSSCHECK,
    "all": None,  # every converted instance
}
DEFAULT_SETS = ["main", "e35j7", "e40j8", "e45j9"]

# The final grid's locked variants, configuration: (plain key, blackbox key),
# from the preliminary results in README.md by the analysis's rule (most
# instances proved, then mean PAR2). Only `lp` has blackbox evidence: the
# prototype never ran `lp-rootcut`, and the ablation's variants are variants
# of `lp`.
FINAL_MODELS = {
    # No evidence: Gecode proves nothing in 10 s under any variant. The root
    # cut, as for every other solver; the prototype's Gecode runs had it too.
    "gecode": ("rootcut", "lp"),
    # The root cut proves de20j3m1, de24j3m1, df18j3m1, df22j3m1, df26j3m1,
    # e20j4m1 and e30j6m1 in under 0.2 s, which the plain model does not in
    # 10 s, and c16j3m1 in 0.04 s instead of 3.3 s.
    "chuffed": ("rootcut", "lp"),
    # No evidence on the plain model: chuffed's choice.
    "chuffed-free": ("rootcut", "lp"),
    # No evidence on the plain model for either search: Chuffed's choice, the
    # other learning solver, and the prototype's Huub baseline.
    "huub": ("rootcut", "lp"),
    "huub-free": ("rootcut", "lp"),
    # No evidence: fixed search proves only df26j3m1, under any variant.
    # cpsat-free's choice.
    "cpsat": ("rootcut", "lp"),
    # The root cut proves df26j3m1 and e30j6m1 faster, and no instance is
    # reported proved by one variant only, so it has the lower PAR2. It ends
    # with a worse cost on e40j8m1 and e50j10m1, which the rule does not count.
    "cpsat-free": ("rootcut", "lp"),
}
# The ablation of the final grid: the preliminary one, at FINAL_TIMEOUT_S, in
# the configurations whose locked blackbox is `lp`.
FINAL_ABLATION = RUN_SETS["ablation"]

# The HiGHS final grid's locked variants, as (setting, model key), without
# the ablation without explanations. From the preliminary highs run set (180
# s, the 20 default instances, highs-blackbox/README.md), by the analysis's
# rule. Plain: plain proves de24j3m1 and df26j3m1, rootcut only de24j3m1.
# Blackbox: lp proves de24j3m1, lp-rootcut nothing. Against plain, lp ends
# with the better schedule on 13 instances and plain on 5, with 2 ties.
HIGHS_FINAL = [("highs", "plain"), ("highs", "lp")]

# Final-grid instances from proved to the largest, with HiGHS's local results
# at 180 s (plain against lp): de24j3m1, proved by both (157 s against 159
# s); df26j3m1, proved by plain only (179 s; lp ends at 658 against 626);
# c24j3m1, where plain finds no schedule and lp one of 620; e30j6m1, unproved
# and close (627 against 634); e45j9m1, where lp is well ahead (1067 against
# 1140); and e50j10m1, the largest (1160 against 1225).
HIGHS_FINAL_INSTANCES = ["de24j3m1", "df26j3m1", "c24j3m1", "e30j6m1", "e45j9m1", "e50j10m1"]

# (instance, model key, configuration): what is known about the crash. A
# known crash is never skipped: it runs, and the cross-check prints whether
# it crashed again.
KNOWN_CRASHES: dict[tuple[str, str, str], str] = {}


def select(sets: list[str], instances: list[str] | None = None) -> list[str]:
    """The instances of the sets, then the named ones, without repeats, in that order."""
    out: list[str] = []
    for s in sets:
        out += hooker.names() if SETS[s] is None else SETS[s]
    out += instances or []
    return list(dict.fromkeys(out))


def final_grid(names: list[str]) -> dict[str, bench.RunSet]:
    """The final grid's run sets on these instances, named as the preliminary ones."""
    ablation = [s for s, (_, blackbox) in FINAL_MODELS.items() if blackbox == "lp"]
    return {
        "main": bench.RunSet(
            {s: [(n, k) for n in names for k in keys] for s, keys in FINAL_MODELS.items()},
            FINAL_TIMEOUT_S,
        ),
        "ablation": bench.RunSet(
            {s: [(n, k) for n in names for k in FINAL_ABLATION] for s in ablation},
            FINAL_TIMEOUT_S,
        ),
    }


def final_highs_grid() -> dict[str, bench.RunSet]:
    """The HiGHS final grid: its instances with the locked HiGHS variants, at 300 s."""
    cells: bench.Cells = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((n, key) for n in HIGHS_FINAL_INSTANCES)
    return {"highs": bench.RunSet(cells, FINAL_TIMEOUT_S)}


def model_files(key: str) -> str:
    """The model files of a cell, joined with ':'."""
    m = MODELS[key]
    files = [MODELS_DIR / ("ps-lp.mzn" if m.lp else "ps.mzn")]
    if m.root_cut:
        files.append(MODELS_DIR / "root-cut.mzn")
    return ":".join(str(f) for f in files)


def data_files(instance: Path, rootcut: Path, key: str, setting: str) -> str:
    """The data files of a cell, joined with ':': instance, root duals, variants, search."""
    m = MODELS[key]
    files = [instance]
    if m.root_cut:
        files.append(rootcut)
    files += [VARIANTS_DIR / f"{v}.dzn" for v in m.variants]
    files += [SEARCH_DIR / f"{s}.dzn" for s in SETTINGS[setting].search]
    return ":".join(str(f) for f in files)


def model_key(model_field: str, data_field: str) -> str:
    """The MODELS key of an instance row's model and data_file columns."""
    names = [Path(f).name for f in model_field.split(":")]
    lp = "ps-lp.mzn" in names
    root_cut = "root-cut.mzn" in names
    variants = tuple(
        Path(f).stem for f in data_field.split(":") if Path(f).parent.name == "variants"
    )
    for key, m in MODELS.items():
        if (m.lp, m.root_cut, m.variants) == (lp, root_cut, variants):
            return key
    raise KeyError(f"no model key for {model_field} with {data_field}")


def write_instance_list(rows: list[tuple[str, str]], setting: str, path: Path) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for name, key in rows:
            data = data_files(hooker.path_of(name), hooker.rootcut_path_of(name), key, setting)
            w.writerow([name, model_files(key), data])


def configuration(name: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    # The library prints its call counters at exit (lpstats.py).
    env = {**lpstats.ENV, **s.env}
    solver = solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=env)
    return Configuration(name=name, solver=solver, free_search=s.free, random_seed=SEED)


def run(
    todo: bench.Cells,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    timeout_s: int = TIMEOUT_S,
    run_set: str = "main",
) -> None:
    """One mzn-bench run per configuration, in out_dir/<configuration>/."""
    for setting, rows in todo.items():
        run_dir = out_dir / setting
        instances = run_dir / "instances.csv"
        write_instance_list(rows, setting, instances)
        print(f"==> {run_set}/{setting}: {len(rows)} runs, {timeout_s} s")
        bench.run(
            instances=instances,
            base=HERE,
            configurations=[configuration(setting, run_dir)],
            out_dir=run_dir,
            timeout=timedelta(seconds=timeout_s),
            job_name=f"planning-scheduling-{run_set}-{setting}",
            mem_cap_mb=MEM_CAP_MB,
            slurm=slurm,
            jobs=jobs,
            dry_run=dry_run,
            extra={"run_set": run_set, "timeout_s": timeout_s, "seed": SEED},
        )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "run_set",
        choices=[*sorted(RUN_SETS), "final", "final-highs"],
        help="final: the final grid (FINAL_MODELS); final-highs: HiGHS's (HIGHS_FINAL)",
    )
    p.add_argument(
        "--sets", nargs="+", choices=sorted(SETS), help="default: " + " ".join(DEFAULT_SETS)
    )
    p.add_argument("--instances", nargs="+", help="these instances (instead of the default sets)")
    p.add_argument("--settings", nargs="+", choices=sorted(SETTINGS), help="default: the run set's")
    p.add_argument("--models", nargs="+", choices=sorted(MODELS), help="default: the run set's")
    p.add_argument("--time-limit", type=int, help="seconds (default 180)")
    bench.add_run_arguments(p)
    args = p.parse_args()

    sets = args.sets if args.sets is not None else ([] if args.instances else DEFAULT_SETS)
    names = select(sets, args.instances)
    if args.run_set == "final-highs":
        if args.sets or args.instances:
            raise SystemExit("final-highs runs its own instances: no --sets or --instances")
        names = HIGHS_FINAL_INSTANCES
    missing = [n for n in names if not hooker.path_of(n).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} instances missing: run instances/hooker.py prepare")
    if args.run_set in ("final", "final-highs"):
        if args.models or args.time_limit:
            raise SystemExit(
                f"{args.run_set} runs the locked models at 300 s: no --models or --time-limit"
            )
        grid = final_grid(names) if args.run_set == "final" else final_highs_grid()
        unknown = set(args.settings or []) - {s for spec in grid.values() for s in spec.cells}
        if unknown:
            raise SystemExit(f"not in the {args.run_set} grid: {' '.join(sorted(unknown))}")
        for name, spec in grid.items():
            todo = {s: rows for s, rows in spec.cells.items() if s in (args.settings or spec.cells)}
            if todo:
                run(
                    todo,
                    RESULTS / args.name / name,
                    slurm=args.slurm,
                    jobs=args.jobs,
                    dry_run=args.dry_run,
                    timeout_s=spec.timeout_s,
                    run_set=name,
                )
        return
    if args.run_set == "highs":
        chosen = HIGHS_CELLS
    else:
        chosen = {s: RUN_SETS[args.run_set] for s in GRID_SETTINGS}
    if args.settings:
        chosen = {s: chosen.get(s, RUN_SETS[args.run_set]) for s in args.settings}
    todo = {s: [(n, k) for n in names for k in (args.models or ks)] for s, ks in chosen.items()}
    run(
        todo,
        RESULTS / args.name / args.run_set,
        slurm=args.slurm,
        jobs=args.jobs,
        dry_run=args.dry_run,
        timeout_s=args.time_limit or TIMEOUT_S,
        run_set=args.run_set,
    )


if __name__ == "__main__":
    main()
