#!/usr/bin/env python3
"""Run the ReLU network experiment, locally or on SLURM.

    uv run python relu/bench.py all --name prelim --jobs 4
    uv run python relu/bench.py long --name try --dry-run
    uv run python relu/bench.py gaps --name prelim --jobs 4
    uv run python relu/bench.py final --name final --slurm
    uv run python relu/bench.py final-highs --name final-highs --slurm

Three preliminary run sets, each with one time limit:

    main   15 instances x every (model, configuration) cell in CELLS     50 s
    long   the study's decisive pairs (LONG) at a longer limit          300 s
    highs  15 instances x the HiGHS cells in HIGHS_CELLS                 50 s

`final` runs the final grid instead: one run set, also named main so that
analysis.py reads it, with the 15 instances and, per configuration, only the
locked plain and blackbox variants of FINAL_MODELS, at 300 s.

`final-highs` is the optional HiGHS part of the final grid, a job set of its
own under its own run name: the run set `highs`, so that analysis.py and
highs-blackbox/analysis.py read it, with the locked HiGHS variants of
HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at 300 s.

A configuration is a solver with the step search (models/search-step.mzn),
fixed (`-step`) or as Chuffed's, Huub's and CP-SAT's free search (`-free`,
-f). `chuffed-nolazy` is Chuffed with --lazy false, which is the best setting
for the decompositions; the blackbox models cannot run with it (Chuffed
needs lazy literals for their explanations), so they use plain `chuffed`.
Gecode has no free search. HiGHS ignores search annotations, so it has one
configuration, `highs`, which runs every model; `highs-noreason` and
`highs-allreason` are its ablations of the blackbox explanations
(MZN_MIP_BLACKBOX_REASONS, see highs-blackbox/README.md).

mzn-bench crosses every instance row with every configuration, so a run set
is one mzn-bench run per configuration, in results/<name>/<run set>/<configuration>/,
with one row per (instance, model) cell of that configuration. An instance
row's `model` column is the model file and its `data_file` the network and
the instance.

`gaps` runs only what the showcase study did not (study.py imports its runs
first): the missing cells of each run set and configuration.

Raw results go to relu/results/<name>/. analysis.py reads them, with the
imported runs. With --slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers
from common.bench import RunSet

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
RESULTS = HERE / "results"

# A run's memory cap. The largest model (a decomposition of h32x3 over seven
# steps) stays far below it.
MEM_CAP_MB = 4096

NETS = ["h8x2", "h16x2", "h32x2", "h16x3", "h32x3"]

# The model of each key, a file in models/.
PLAIN = ["dec-max", "dec-qmax", "dec-bigm"]
BLACKBOX = ["bb-interval", "bb-linear", "bb-linear-back", "value"]
MODELS = {key: f"relu-{key}.mzn" for key in [*PLAIN, *BLACKBOX]}


@dataclass(frozen=True)
class Setting:
    """A solver with the step search: one mzn-bench configuration."""

    solver: str
    free: bool = False
    flags: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)


NOLAZY = {"lazy": "false"}
SETTINGS = {
    "gecode-step": Setting(solvers.GECODE),
    "chuffed-nolazy-step": Setting(solvers.CHUFFED, flags=NOLAZY),
    "chuffed-nolazy-free": Setting(solvers.CHUFFED, free=True, flags=NOLAZY),
    "chuffed-step": Setting(solvers.CHUFFED),
    "chuffed-free": Setting(solvers.CHUFFED, free=True),
    "huub-step": Setting(solvers.HUUB),
    "huub-free": Setting(solvers.HUUB, free=True),
    "cpsat-step": Setting(solvers.CPSAT),
    "cpsat-free": Setting(solvers.CPSAT, free=True),
    "highs": Setting(solvers.HIGHS),
    "highs-noreason": Setting(solvers.HIGHS, env={"MZN_MIP_BLACKBOX_REASONS": "none"}),
    "highs-allreason": Setting(solvers.HIGHS, env={"MZN_MIP_BLACKBOX_REASONS": "all"}),
}

# The models each configuration runs in `main`. Each solver gets its plain
# candidates (README, "Choosing the baselines") and every blackbox variant.
CELLS = {
    "gecode-step": ["dec-max", *BLACKBOX],
    "chuffed-nolazy-step": ["dec-qmax"],
    "chuffed-nolazy-free": ["dec-qmax"],
    "chuffed-step": BLACKBOX,
    "chuffed-free": BLACKBOX,
    "huub-step": ["dec-qmax", "dec-bigm", *BLACKBOX],
    "huub-free": ["dec-qmax", "dec-bigm", *BLACKBOX],
    "cpsat-step": ["dec-qmax", "dec-bigm", *BLACKBOX],
    "cpsat-free": ["dec-qmax", "dec-bigm", *BLACKBOX],
}

# HiGHS runs every plain model, since which one a MIP solver does best on is
# its own question, and every blackbox model. By default it explains the
# bounds blackboxes and not the value blackbox; each ablation flips one of
# them.
HIGHS_CELLS = {
    "highs": [*PLAIN, *BLACKBOX],
    "highs-noreason": ["bb-interval", "bb-linear", "bb-linear-back"],
    "highs-allreason": ["value"],
}

# Every network and both families, from instances every configuration
# proves through ones nothing proves in the limit.
MAIN_INSTANCES = [
    "h8x2-p3a",
    "h8x2-p4a",
    "h8x2-c5b",
    "h8x2-c6a",
    "h16x2-p3b",
    "h16x2-p4b",
    "h16x2-c4b",
    "h16x2-c6b",
    "h32x2-p4a",
    "h32x2-c5a",
    "h16x3-p3a",
    "h16x3-c4a",
    "h32x3-p4b",
    "h32x3-c5b",
    "h32x3-c7a",
]

# The study's second pass: for the best plain model and value, with the step
# search, the side of each pair that did not finish within 50 s, at 300 s.
LONG = {
    "gecode-step": [
        ("h16x2-c6b", "dec-max"),
        ("h16x2-c6b", "value"),
        ("h32x2-c5a", "dec-max"),
        ("h32x2-p4a", "dec-max"),
        ("h32x3-c5b", "dec-max"),
        ("h32x3-p4b", "dec-max"),
    ],
    "chuffed-nolazy-step": [
        (i, "dec-qmax")
        for i in [
            "h16x2-c6b",
            "h16x2-p4b",
            "h16x3-c4a",
            "h32x2-c5a",
            "h32x2-p4a",
            "h32x3-c5b",
            "h32x3-c7a",
            "h32x3-p4b",
            "h8x2-c5b",
            "h8x2-c6a",
        ]
    ],
    "chuffed-step": [("h32x3-c7a", "value")],
    "huub-step": [
        ("h16x2-c6b", "dec-qmax"),
        ("h16x2-c6b", "value"),
        ("h16x2-p4b", "dec-qmax"),
        ("h32x3-c5b", "dec-qmax"),
        ("h32x3-p4b", "dec-qmax"),
        ("h8x2-c5b", "dec-qmax"),
        ("h8x2-p4a", "dec-qmax"),
    ],
    "cpsat-step": [
        ("h16x2-c6b", "dec-bigm"),
        ("h16x2-c6b", "value"),
        ("h16x2-p4b", "dec-bigm"),
        ("h32x3-c5b", "dec-bigm"),
        ("h32x3-p4b", "dec-bigm"),
        ("h8x2-c5b", "dec-bigm"),
        ("h8x2-p4a", "dec-bigm"),
    ],
}


def run_sets() -> dict[str, RunSet]:
    main_cells = {s: [(i, m) for i in MAIN_INSTANCES for m in ms] for s, ms in CELLS.items()}
    highs_cells = {s: [(i, m) for i in MAIN_INSTANCES for m in ms] for s, ms in HIGHS_CELLS.items()}
    return {
        "main": RunSet(main_cells, 50),
        "long": RunSet(LONG, 300),
        "highs": RunSet(highs_cells, 50),
    }


# The final grid's locked variants. For each configuration (a solver and a
# search), the plain and the blackbox variant as (setting, model key), chosen
# from the preliminary main run set (50 s, README "Results") by the analysis's
# rule: most instances proved, ties broken by mean PAR2. Chuffed's plain side
# runs under its best plain setting, --lazy false, and its blackbox side under
# plain Chuffed, since the blackbox explanations need lazy literals.
FINAL_MODELS = {
    # dec-max is the study's Gecode baseline (README, "Choosing the baselines").
    # value and bb-interval both prove 12; value has the lower PAR2 (23.6 s against 26.9 s).
    "gecode-step": (("gecode-step", "dec-max"), ("gecode-step", "value")),
    # dec-qmax without lazy literals is the study's Chuffed baseline (5 proved).
    # value proves 14, bb-interval 13.
    "chuffed-step": (("chuffed-nolazy-step", "dec-qmax"), ("chuffed-step", "value")),
    # dec-qmax as above (2 proved). bb-interval and bb-linear prove 13 and value 12;
    # bb-interval has the lower PAR2 (18.0 s against 22.3 s).
    "chuffed-free": (("chuffed-nolazy-free", "dec-qmax"), ("chuffed-free", "bb-interval")),
    # dec-qmax and dec-bigm prove 3; dec-qmax has the lower PAR2 (83.6 s against 84.3 s).
    # Every blackbox proves 12; value has the lowest PAR2 (21.9 s against 22.5 s).
    "huub-step": (("huub-step", "dec-qmax"), ("huub-step", "value")),
    # dec-qmax and dec-bigm prove 2; dec-qmax has the lower PAR2 (89.6 s against 90.8 s).
    # value proves 14, every other blackbox 12.
    "huub-free": (("huub-free", "dec-qmax"), ("huub-free", "value")),
    # dec-bigm proves 5, dec-qmax 4. bb-interval and value prove 11; bb-interval has
    # the lower PAR2 (34.57 s against 34.62 s).
    "cpsat-step": (("cpsat-step", "dec-bigm"), ("cpsat-step", "bb-interval")),
    # dec-bigm proves 3, dec-qmax 2. bb-linear-back proves 8, every other blackbox 5.
    "cpsat-free": (("cpsat-free", "dec-bigm"), ("cpsat-free", "bb-linear-back")),
}

FINAL_TIMEOUT_S = 300


def final_run_sets() -> dict[str, RunSet]:
    """The final grid: every instance with the locked variants, all at 300 s."""
    models: dict[str, list[str]] = {}
    for variants in FINAL_MODELS.values():
        for setting, key in variants:
            models.setdefault(setting, []).append(key)
    cells = {s: [(i, m) for i in MAIN_INSTANCES for m in ms] for s, ms in models.items()}
    return {"main": RunSet(cells, FINAL_TIMEOUT_S)}


# The HiGHS final grid's locked variants, chosen from the preliminary highs
# run set (50 s, highs-blackbox/README.md) by the same rule, as (setting,
# model key). Plain: dec-bigm and dec-max prove 3 each; dec-bigm has the lower
# PAR2 (83.3 s against 84.3 s). Blackbox with explanations: bb-linear-back,
# bb-linear and bb-interval prove 3 each; bb-linear-back has the lowest PAR2
# (81.1 s, then 82.7 s). value has a lower PAR2 still (80.6 s), but under
# `highs` a value blackbox runs without explanations. The ablation runs
# bb-linear-back without explanations, which proved 5 there: the one blackbox
# where explanations cost proofs.
HIGHS_FINAL = [("highs", "dec-bigm"), ("highs", "bb-linear-back"),
               ("highs-noreason", "bb-linear-back")]  # fmt: skip

# The instances HiGHS proved in the preliminary run (h8x2-p3a, h16x2-p3b,
# h16x3-p3a), those that only some of its variants proved (h8x2-p4a, h8x2-c5b,
# h16x2-c4b, h16x2-p4b), and three that none came close to, one per size.
HIGHS_FINAL_INSTANCES = ["h8x2-p3a", "h8x2-p4a", "h8x2-c5b", "h8x2-c6a", "h16x2-p3b",
                         "h16x2-p4b", "h16x2-c4b", "h32x2-c5a", "h16x3-p3a",
                         "h32x3-c7a"]  # fmt: skip


def final_highs_run_sets() -> dict[str, RunSet]:
    """The HiGHS final grid: its instances with the locked HiGHS variants, at 300 s."""
    cells: dict[str, list[tuple[str, str]]] = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((i, key) for i in HIGHS_FINAL_INSTANCES)
    return {"highs": RunSet(cells, FINAL_TIMEOUT_S)}


def data_files(name: str, root: Path = HERE) -> list[Path]:
    """The network and the instance of an instance name <net>-<spec>."""
    net, spec = name.split("-")
    return [root / "nets" / f"{net}.dzn", root / "instances" / net / f"{spec}.dzn"]


def write_instance_list(rows: list[tuple[str, str]], path: Path, data=data_files) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for name, key in rows:
            files = ":".join(str(f) for f in data(name))
            w.writerow([name, str(MODELS_DIR / MODELS[key]), files])


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    name = Path(model_field).name
    for key, file in MODELS.items():
        if Path(file).name == name:
            return key
    raise KeyError(f"no model {name}")


def configuration(name: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=s.env),
        free_search=s.free,
        other_flags=dict(s.flags),
        extra_model_files=[MODELS_DIR / "search-step.mzn"],
    )


def run(
    run_set: str,
    spec: RunSet,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    data=data_files,
) -> None:
    """One mzn-bench run per configuration, in out_dir/<configuration>/."""
    for setting, rows in spec.cells.items():
        run_dir = out_dir / setting
        instances = run_dir / "instances.csv"
        write_instance_list(rows, instances, data)
        print(f"==> {run_set}/{setting}: {len(rows)} runs, {spec.timeout_s} s")
        bench.run(
            instances=instances,
            base=HERE,
            configurations=[configuration(setting, run_dir)],
            out_dir=run_dir,
            timeout=timedelta(seconds=spec.timeout_s),
            job_name=f"relu-{run_set}-{setting}",
            mem_cap_mb=MEM_CAP_MB,
            slurm=slurm,
            jobs=jobs,
            dry_run=dry_run,
            extra={"run_set": run_set, "timeout_s": spec.timeout_s},
        )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sets = run_sets()
    p.add_argument("run_set", choices=[*sets, "all", "gaps", "final", "final-highs"])
    bench.add_run_arguments(p)
    args = p.parse_args()

    if args.run_set == "gaps":
        from relu import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo = bench.gaps(sets, done)
    elif args.run_set == "final":
        todo = final_run_sets()
    elif args.run_set == "final-highs":
        todo = final_highs_run_sets()
    else:
        todo = {name: sets[name] for name in (sets if args.run_set == "all" else [args.run_set])}

    for name, spec in todo.items():
        run(
            name,
            spec,
            RESULTS / args.name / name,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
