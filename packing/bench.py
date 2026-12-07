#!/usr/bin/env python3
"""Run the square-packing experiment, locally or on SLURM.

    uv run python packing/bench.py final --name final --slurm
    uv run python packing/bench.py final-highs --name final-highs --slurm
    uv run python packing/bench.py all --name prelim --jobs 4
    uv run python packing/bench.py long --name try --dry-run
    uv run python packing/bench.py gaps --name prelim --jobs 4

Three preliminary run sets, each with one time limit:

    main   each configuration's (instance, model) cells in MAIN     60 s
    long   the decisive pairs and the partridge runs in LONG        300 s
    highs  HIGHS_INSTANCES x the HiGHS cells in HIGHS_CELLS          60 s

`final` is the final grid, one run set at FINAL_TIMEOUT_S (300 s): each
configuration runs its locked plain and blackbox models (FINAL_MODELS, per
family) on its MAIN instances (FINAL_INSTANCES), partridge included. It is
written as run set `main`, so analysis.py reads it unchanged; analyse it with
`analysis.py --name <name> --no-import`.

`final-highs` is the optional HiGHS part of the final grid, a job set of its
own under its own run name: the run set `highs`, so that
highs-blackbox/extract.py finds it, with the locked HiGHS models of
HIGHS_FINAL on the instances of HIGHS_FINAL_INSTANCES, at 300 s.

There are three families: consecutive squares in the smallest square (`sq`),
consecutive squares in a fixed rectangle (`rect`, a decision problem) and
minimizing partridge packing (`partridge`). The family fixes the search
(FAMILY_SEARCH): side first, smallest first, on `sq`, so the first packing is
optimal and the rest of the run is the proof; branch and bound from the board
downwards on `partridge`; and on `rect` the side is fixed, so the two are the
same. A model key is a file in models/ (MODELS), and a configuration is a
solver with fixed or free search (SETTINGS). HiGHS ignores search
annotations, so it has one configuration, `highs`, which runs every model
with the family's search file; `highs-noreason` is its ablation of the
blackbox explanations (MZN_MIP_BLACKBOX_REASONS, see
highs-blackbox/README.md). Every blackbox here is a bounds blackbox, which
HiGHS explains by default, so there is no ablation that adds explanations.
HiGHS is not in `final`; `final-highs` runs it.

Each solver runs the instances matched to its strength: the comparison is
only within a solver, and Chuffed, Huub and CP-SAT prove in a second what
takes Gecode a minute. HiGHS is weaker than Gecode here: in a minute it
proves the squares up to about N = 16, decides some of the rectangles with
N = 15 to 17 and proves partridge-n5, and on Gecode's larger instances it
does not finish the root node. Its instances (HIGHS_INSTANCES) are Gecode's
shifted down, so that each family runs from instances it proves to ones out
of its reach.

mzn-bench crosses every instance row with every configuration, and the
search file depends on the family, so a run set is one mzn-bench run per
family and configuration, in results/<name>/<run set>/<family>/<configuration>/,
with one row per (instance, model) cell.

`gaps` runs only what the showcase study did not (study.py imports its runs
first): the missing cells of each run set and configuration.

Raw results go to packing/results/<name>/. analysis.py reads them, with the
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
from common.bench import Cells, RunSet

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
INSTANCES_DIR = HERE / "instances"
RESULTS = HERE / "results"

# A run's memory cap. The largest model (the order blackbox on partridge-n10,
# 55 squares) stays far below it.
MEM_CAP_MB = 4096

FAMILIES = ["sq", "rect", "partridge"]
FAMILY_SEARCH = {"sq": "up", "rect": "down", "partridge": "down"}

# Plain models, blackbox models, and the blackbox each one adds.
PLAIN = ["so-split", "lb-disj", "cheb-shell", "so-interval"]
BLACKBOX = {
    "so-split-strip": ("so-split", "strip"),
    "so-split-waste": ("so-split", "waste"),
    "so-split-both": ("so-split", "strip and waste"),
    "bb-colmajor": ("lb-disj", "column-major order"),
    "bb-chebyshev": ("cheb-shell", "Chebyshev order"),
    "bb-colmajor-waste": ("bb-colmajor", "waste"),
    "bb-chebyshev-waste": ("bb-chebyshev", "waste"),
}
MODELS = [*PLAIN, *BLACKBOX]


@dataclass(frozen=True)
class Setting:
    """A solver with fixed or free search: one mzn-bench configuration per family."""

    solver: str
    free: bool = False
    env: dict = field(default_factory=dict)


SETTINGS = {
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

SQ = {n: f"sq-n{n}" for n in range(2, 36)}
PARTRIDGE = [f"partridge-n{n}" for n in (8, 9, 10)]
# For N = 18..21, the optimal box of Huang and Korf (2013) and three
# infeasible candidates (instances/generate.py).
RECT_N18_N21 = [
    "rect-n18-69x31",
    "rect-n18-61x35",
    "rect-n18-52x41",
    "rect-n18-71x30",
    "rect-n19-53x47",
    "rect-n19-54x46",
    "rect-n19-71x35",
    "rect-n19-69x36",
    "rect-n20-85x34",
    "rect-n20-76x38",
    "rect-n20-74x39",
    "rect-n20-78x37",
    "rect-n21-88x38",
    "rect-n21-76x44",
]
# The rectangles Chuffed does not prove in a second, up to N = 22.
RECT_HARD = [
    "rect-n19-54x46",
    "rect-n20-85x34",
    "rect-n20-76x38",
    "rect-n21-88x38",
    "rect-n21-76x44",
    "rect-n22-98x39",
    "rect-n22-78x49",
    "rect-n22-91x42",
]
# Huub and CP-SAT run Chuffed's instances: they decide the smaller ones in a
# second too.
LCG_INSTANCES = [SQ[n] for n in range(20, 25)] + RECT_HARD

STRIP = ["so-split", "so-split-strip"]
ORDER = ["lb-disj", "bb-colmajor"]
PARTRIDGE_ORDER = ["cheb-shell", "bb-chebyshev"]


def cross(instances: list[str], models: list[str]) -> list[tuple[str, str]]:
    return [(i, m) for i in instances for m in models]


# Each block is one comparison (README, "Configurations"). Every blackbox
# model is paired in analysis.py with the plain model it extends, under the
# same configuration.
MAIN: Cells = {
    "gecode": [
        # The wasted-space blackboxes on the strongest plain model, and the 2D
        # bound on the order search, where it can fire.
        *cross(
            [SQ[n] for n in range(18, 24)],
            [*STRIP, "so-split-waste", *ORDER, "bb-colmajor-waste"],
        ),
        *cross(RECT_N18_N21, STRIP),
        # The order blackbox against the partridge post's disjunctive model,
        # with the same search, on sizes where both can finish.
        *cross([SQ[n] for n in range(13, 18)], ORDER),
        # The partridge post's setting: anytime quality.
        *cross(PARTRIDGE, [*ORDER, *PARTRIDGE_ORDER, "bb-chebyshev-waste", *STRIP]),
    ],
    **{
        s: [
            *cross(PARTRIDGE, [*PARTRIDGE_ORDER, *STRIP]),
            *cross(LCG_INSTANCES, STRIP),
        ]
        for s in ("chuffed", "chuffed-free")
    },
    **{s: cross(LCG_INSTANCES, STRIP) for s in ("huub", "huub-free", "cpsat", "cpsat-free")},
}

# The study's second pass: for each solver's best plain model and the
# blackbox, the side of each pair that did not finish within 60 s. And the
# partridge family at the longer limit, where the anytime quality of the
# order searches shows.
LONG: Cells = {
    "gecode": [
        ("rect-n19-71x35", "so-split"),
        ("rect-n20-74x39", "so-split"),
        ("rect-n20-76x38", "so-split"),
        ("rect-n20-78x37", "so-split"),
        ("rect-n20-78x37", "so-split-strip"),
        ("rect-n21-76x44", "so-split"),
        *cross(PARTRIDGE, [*ORDER, *PARTRIDGE_ORDER, "bb-chebyshev-waste", *STRIP]),
    ],
    "chuffed": [
        ("rect-n20-76x38", "so-split"),
        ("rect-n21-88x38", "so-split"),
        ("rect-n21-88x38", "so-split-strip"),
        *cross(PARTRIDGE, [*PARTRIDGE_ORDER, *STRIP]),
    ],
    "chuffed-free": cross(PARTRIDGE, [*PARTRIDGE_ORDER, *STRIP]),
    "huub": [
        ("rect-n20-76x38", "so-split"),
        ("rect-n22-98x39", "so-split"),
        ("rect-n22-98x39", "so-split-strip"),
    ],
    "cpsat": [("rect-n20-76x38", "so-split"), ("rect-n20-76x38", "so-split-strip")],
}

# HiGHS's instances: the squares for N = 10..20, every rectangle for
# N = 15..18, and partridge for N = 5 up to 8, the first size with a perfect
# packing. Each family runs from instances HiGHS proves in seconds to ones
# where it does not finish the root node in the limit.
HIGHS_INSTANCES = [
    *(SQ[n] for n in range(10, 21)),
    *sorted(p.stem for n in range(15, 19) for p in INSTANCES_DIR.glob(f"rect-n{n}-*.dzn")),
    *(f"partridge-n{n}" for n in range(5, 9)),
]

# HiGHS runs every plain model, since which one a MIP solver does best on is
# its own question, and every blackbox model. It explains every blackbox here
# by default; the ablation runs the blackbox models without the
# explanations.
HIGHS_CELLS: Cells = {
    "highs": cross(HIGHS_INSTANCES, MODELS),
    "highs-noreason": cross(HIGHS_INSTANCES, list(BLACKBOX)),
}


def family(instance: str) -> str:
    return instance.split("-n")[0]


def run_sets() -> dict[str, RunSet]:
    return {
        "main": RunSet(MAIN, 60),
        "long": RunSet(LONG, 300),
        "highs": RunSet(HIGHS_CELLS, 60),
    }


# The final grid: 300 s per run, compilation included.
FINAL_TIMEOUT_S = 300

# Each configuration's instances in the final grid, per family: those its
# x-first models ran in MAIN, matched to the solver's strength. Huub and CP-SAT
# ran no partridge instances.
GECODE_FINAL = {"sq": [SQ[n] for n in range(18, 24)], "rect": RECT_N18_N21, "partridge": PARTRIDGE}
LCG_FINAL = {"sq": [SQ[n] for n in range(20, 25)], "rect": RECT_HARD}
FINAL_INSTANCES = {
    "gecode": GECODE_FINAL,
    "chuffed": LCG_FINAL | {"partridge": PARTRIDGE},
    "chuffed-free": LCG_FINAL | {"partridge": PARTRIDGE},
    **{s: LCG_FINAL for s in ("huub", "huub-free", "cpsat", "cpsat-free")},
}

# The final grid's locked variants, (plain, blackbox) per configuration and
# family, chosen from the preliminary runs (results/prelim, study runs
# included). On sq and rect, by analysis.py's rule: most instances solved,
# ties broken by mean PAR2; "a/b" below is solved out of instances, at 60 s.
# On partridge, which measures quality, by the best side found, as in the
# partridge table: fewest instances without a packing, then the smallest sum
# of sides over partridge-n8..10, at 300 s, ties broken at 60 s. The Korf 2D
# bound wins nowhere.
FINAL_MODELS = {
    "gecode": {
        # so-split 4/6 against lb-disj 0/6; so-split-strip 5/6 against
        # so-split-waste and bb-colmajor-waste 4/6 and bb-colmajor 1/6.
        "sq": ("so-split", "so-split-strip"),
        # The only pair run: so-split-strip 12/14 against so-split 8/14.
        "rect": ("so-split", "so-split-strip"),
        # At 300 s, cheb-shell and lb-disj end on sides 37, 47 and 57; at 60 s,
        # lb-disj ends on 48 for N = 9. so-split finds no packing for N = 9
        # and 10. Of the blackboxes, bb-colmajor ends on 37, 46 and 57 at
        # 300 s and bb-chebyshev on 37, 47 and 57: one side in a single run,
        # which is noise, and the two tie at 60 s. bb-chebyshev extends
        # cheb-shell with the same search, so the pair is like-for-like.
        # so-split-strip proves 36 for N = 8 but finds no packing for N = 9
        # and 10.
        "partridge": ("cheb-shell", "bb-chebyshev"),
    },
    "chuffed": {
        # so-split is the best plain model (README, "Choosing the baseline");
        # so-split-strip is the only blackbox run: both 4/5.
        "sq": ("so-split", "so-split-strip"),
        # so-split-strip 5/8 against so-split 4/8.
        "rect": ("so-split", "so-split-strip"),
        # At 300 s, so-split and so-split-strip end on 36 (proved), 46 and
        # 56, cheb-shell on 37, 46 and 57 and bb-chebyshev on 37, 47 and 57.
        # (At 60 s, the x-first models end on 90 for N = 10.)
        "partridge": ("so-split", "so-split-strip"),
    },
    "chuffed-free": {
        # Both 4/5, the only pair run.
        "sq": ("so-split", "so-split-strip"),
        # Both 8/8, the only pair run.
        "rect": ("so-split", "so-split-strip"),
        # All four models end on 36 (proved), 46 and 56 at 60 s and 300 s.
        # analysis.py's rule breaks the tie: all prove 1/3, and at 300 s
        # so-split has the lower PAR2 of the plain models (407.6 against 414.1
        # for cheb-shell), so-split-strip of the blackbox models (403.9
        # against 408.6 for bb-chebyshev).
        "partridge": ("so-split", "so-split-strip"),
    },
    # Huub and CP-SAT run only so-split, the best plain model in Gecode and
    # Chuffed, and its strip blackbox.
    **{
        s: {"sq": ("so-split", "so-split-strip"), "rect": ("so-split", "so-split-strip")}
        for s in ("huub", "huub-free", "cpsat", "cpsat-free")
    },
}

FINAL: Cells = {
    s: [(i, m) for fam, pair in fams.items() for i in FINAL_INSTANCES[s][fam] for m in pair]
    for s, fams in FINAL_MODELS.items()
}


def final_run_sets() -> dict[str, RunSet]:
    """The final grid, named `main` so that analysis.py reads it as it reads the main run set."""
    return {"main": RunSet(FINAL, FINAL_TIMEOUT_S)}


# The HiGHS final grid's locked models, as (setting, model key), both with
# the blackbox explanations on. They are HiGHS's best plain and best
# blackbox model in the preliminary highs run set (60 s, 31 instances) by
# the experiments' rule, most proved and then mean PAR2: so-interval proves
# 12 (PAR2 77.9 s) and bb-colmajor 12 (78.0 s). The margin is one instance:
# cheb-shell also proves 12 (79.2 s), and so-split and so-split-strip, the
# pair the CP final grid locks, prove 11. Every model but lb-disj proves
# sq-n10..15, and every model proves partridge-n5 and no larger partridge;
# the two locked models decide five rectangles each, not the same five.
HIGHS_FINAL = [("highs", "so-interval"), ("highs", "bb-colmajor")]

# A subset of HIGHS_INSTANCES, not of the final grid's instances: HiGHS
# proves no square from N = 16 on in 60 s, and the final grid's squares start
# at N = 18 (Gecode) and 20 (the learning solvers), so on the final grid's
# instances it would prove nothing. The squares run from sq-n12, proved in
# seconds, to sq-n18 and sq-n20, which the final grid shares; the
# rectangles are the optimal box and its most square infeasible candidate
# for N = 15, 16 and 18 (N = 18 is also in the final grid); partridge runs
# N = 5, 6 and 8, the last also in the final grid. In the preliminary runs
# HiGHS decides both N = 15 rectangles and rect-n18-69x31 (bb-colmajor only),
# none of the other three, and proves partridge-n5 only.
HIGHS_FINAL_INSTANCES = [
    *(SQ[n] for n in (12, 14, 15, 16, 18, 20)),
    "rect-n15-55x23",
    "rect-n15-36x35",
    "rect-n16-54x28",
    "rect-n16-42x36",
    "rect-n18-69x31",
    "rect-n18-52x41",
    *(f"partridge-n{n}" for n in (5, 6, 8)),
]


def final_highs_run_sets() -> dict[str, RunSet]:
    """The HiGHS final grid: its instances with the locked HiGHS models, at 300 s."""
    cells: dict[str, list[tuple[str, str]]] = {}
    for setting, key in HIGHS_FINAL:
        cells.setdefault(setting, []).extend((i, key) for i in HIGHS_FINAL_INSTANCES)
    return {"highs": RunSet(cells, FINAL_TIMEOUT_S)}


def data_file(name: str, root: Path = INSTANCES_DIR) -> Path:
    """The .dzn file of an instance name."""
    return root / f"{name}.dzn"


def model_file(key: str) -> Path:
    return MODELS_DIR / f"{key}.mzn"


def write_instance_list(rows: list[tuple[str, str]], path: Path, data=data_file) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for name, key in rows:
            w.writerow([name, str(model_file(key)), str(data(name))])


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    key = Path(model_field).stem
    if key not in MODELS:
        raise KeyError(f"no model {key}")
    return key


def configuration(name: str, search: str, run_dir: Path) -> Configuration:
    s = SETTINGS[name]
    return Configuration(
        name=name,
        solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=s.env),
        free_search=s.free,
        extra_model_files=[MODELS_DIR / f"search-{search}.mzn"],
    )


def run(
    run_set: str,
    spec: RunSet,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    data=data_file,
    family_search: dict[str, str] = FAMILY_SEARCH,
) -> None:
    """One mzn-bench run per family and configuration, in out_dir/<family>/<configuration>/."""
    for setting, cells in spec.cells.items():
        for fam in FAMILIES:
            rows = [(i, m) for i, m in cells if family(i) == fam]
            if not rows:
                continue
            run_dir = out_dir / fam / setting
            instances = run_dir / "instances.csv"
            write_instance_list(rows, instances, data)
            search = family_search[fam]
            print(f"==> {run_set}/{fam}/{setting}: {len(rows)} runs, {spec.timeout_s} s")
            bench.run(
                instances=instances,
                base=HERE,
                configurations=[configuration(setting, search, run_dir)],
                out_dir=run_dir,
                timeout=timedelta(seconds=spec.timeout_s),
                job_name=f"packing-{run_set}-{fam}-{setting}",
                mem_cap_mb=MEM_CAP_MB,
                slurm=slurm,
                jobs=jobs,
                dry_run=dry_run,
                extra={
                    "run_set": run_set,
                    "family": fam,
                    "search": search,
                    "timeout_s": spec.timeout_s,
                },
            )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sets = run_sets()
    p.add_argument("run_set", choices=[*sets, "all", "gaps", "final", "final-highs"])
    bench.add_run_arguments(p)
    args = p.parse_args()

    if args.run_set == "final":
        todo = final_run_sets()
    elif args.run_set == "final-highs":
        todo = final_highs_run_sets()
    elif args.run_set == "gaps":
        from packing import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo = bench.gaps(sets, done)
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
