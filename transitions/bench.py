#!/usr/bin/env python3
"""Run the transition experiment, locally or on SLURM.

    uv run python transitions/bench.py all --name prelim --jobs 4
    uv run python transitions/bench.py ari18r --name try --slurm
    uv run python transitions/bench.py sine --name try --dry-run
    uv run python transitions/bench.py highs-sine --name try --dry-run
    uv run python transitions/bench.py gaps --name prelim --jobs 4
    uv run python transitions/bench.py final --name final --slurm
    uv run python transitions/bench.py final-highs --name final-highs --slurm

The run sets below each have one time limit; `all` runs them one after another.
The first five are each one mzn-bench run (instances x configurations).

    ari18r   13 instances x {table, pwl, bb-pwl}            x MAIN    60 s
    ari15     6 instances x {table, pwl, bb-pwl}            x MAIN    20 s
    sine      3 instances x {table, pwl, bb-sine, bb-pwl}   x MAIN    60 s
    lns       the 2 ari18r instances with wide windows
                          x {table, pwl, bb-pwl}            x gecode-lns  60 s
    coarse    4 ari18r instances x {bb-pwl-coarse}          x LCG     60 s
    long      (instance, model) cells over four settings             300 s
    highs-ari18r  the ari18r instances x the HiGHS cells (HIGHS_CELLS)  60 s
    highs-ari15   the ari15 instances x the HiGHS cells                 20 s
    highs-sine    the sine instances x the HiGHS cells                  60 s

The long run set is the showcase study's second pass (LONG below): the
like-for-like pairs gecode-fixed table and pwl against bb-pwl, chuffed-fixed
pwl against bb-pwl, and huub-free and cpsat-free pwl against bb-pwl, on the
instances where one side of the pair did not finish within 60 s. Only the
unfinished side is rerun, since a run that finished cannot change with a
longer limit, and of the instances where neither side finished, only one
per pair. Its cells differ per setting, so it runs as one mzn-bench run per
setting, in results/<name>/long/<setting>/.

MAIN is every solver with the model's fixed search, and the three LCG solvers
(Chuffed, Huub, CP-SAT) also with free search (-f); LCG is the LCG part of
MAIN, the solvers that use the reason blueprint. Gecode has no free search;
on the wide-window instances, where depth-first search is far from the
optimum, it also runs large neighbourhood search (search-lns.mzn).

HiGHS ignores search annotations, so it has one configuration, `highs`,
which runs every model of a family in a run set of its own, at the limit of
that family's main run set. Both blackboxes are bounds blackboxes, which
HiGHS explains from the reason blueprint; `highs-noreason` runs them without
the explanations (MZN_MIP_BLACKBOX_REASONS, see highs-blackbox/README.md).
The two configurations run different models, so each HiGHS run set runs as
one mzn-bench run per configuration, in results/<name>/<run set>/<setting>/.
The HiGHS run sets are preliminary: the final grid leaves them out.

An instance row of a run set is one instance with one model: mzn-bench's
`model` column holds the model files (with the reason blueprint for a
blackbox model) and `data_file` the data files that model reads. The search
is part of the configuration, as an extra model file. Instances come from
make_instances.py, which must have run first.

`gaps` runs only what the showcase study did not (study.py imports its runs
first): for each run set and configuration, the missing (instance, model)
rows at that run set's limit, as one mzn-bench run in
results/<name>/<run set>/<configuration>/.

`final` is the final grid (FINAL_MODELS below): the run sets ari18r, ari15,
sine, lns and coarse under the same names, every run at 300 s, and each
configuration with only its locked plain and blackbox model. The coarse
ablation keeps bb-pwl-coarse, against the locked bb-pwl. There is no long
run set: at 300 s it would repeat the others. The configurations of a run
set no longer share their rows, so ari18r runs as one mzn-bench run per
configuration, in results/<name>/ari18r/<configuration>/.

`final-highs` is HiGHS's final grid (HIGHS_FINAL below), part of an optional
HiGHS job set launched after the main grid. It runs the HiGHS run sets
highs-ari18r, highs-ari15 and highs-sine under the same names, so that
analysis.py and highs-blackbox/analysis.py read it as they read the
preliminary ones, every run at 300 s. `highs` runs the locked plain and
blackbox model of each family, and `highs-noreason` the locked blackbox
model, the explanation ablation. It runs on a subset of the final grid's
instances (HIGHS_FINAL_INSTANCES) that spans what HiGHS reaches.

Raw results go to transitions/results/<name>/<run set>/. analysis.py reads
them, with the imported runs (leave those out with --no-import for `final`).
With --slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple

from mzn_bench import Configuration

from common import bench, solvers
from common.bench import RunSet

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
GENERATED = HERE / "instances" / "generated"
RESULTS = HERE / "results"
SELECTION = HERE / "instances" / "selection.json"

# A run's memory cap. Gecode's largest plain model (the ari15 table at
# S = 100, 16 M entries) stays well below it. CP-SAT's table model on some
# IGP-18 instances and Chuffed's pwl model on the largest sine instance do
# not; the analysis counts such a run as unsolved.
MEM_CAP_MB = 8192


@dataclass(frozen=True)
class Model:
    """One way to state the transition constraint."""

    files: tuple[str, ...]  # relative to transitions/
    data: str  # suffix of the data file besides the shared <name>.dzn
    blackbox: bool


MODELS = {
    "table": Model(("models/td-table.mzn",), "-table.dzn", blackbox=False),
    "pwl": Model(("models/td-pwl.mzn",), "-pwl.dzn", blackbox=False),
    "bb-pwl": Model(("models/td-bb-pwl.mzn", "models/reason-exact.mzn"), "-pwl.dzn", blackbox=True),
    "bb-pwl-coarse": Model(
        ("models/td-bb-pwl.mzn", "models/reason-coarse.mzn"), "-pwl.dzn", blackbox=True
    ),
    "bb-sine": Model(
        ("models/td-bb-sine.mzn", "models/reason-exact.mzn"), "-sine.dzn", blackbox=True
    ),
    "bb-sine-coarse": Model(
        ("models/td-bb-sine.mzn", "models/reason-coarse.mzn"), "-sine.dzn", blackbox=True
    ),
}


@dataclass(frozen=True)
class Setting:
    """A solver with a search: one mzn-bench configuration."""

    solver: str
    search: str  # file in models/
    free: bool = False
    flags: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)


SETTINGS = {
    "gecode-fixed": Setting(solvers.GECODE, "search-fixed.mzn"),
    "gecode-lns": Setting(solvers.GECODE, "search-lns.mzn", flags={"restart": "luby"}),
    "chuffed-fixed": Setting(solvers.CHUFFED, "search-fixed.mzn"),
    "chuffed-free": Setting(solvers.CHUFFED, "search-fixed.mzn", free=True),
    "huub-fixed": Setting(solvers.HUUB, "search-fixed.mzn"),
    "huub-free": Setting(solvers.HUUB, "search-fixed.mzn", free=True),
    "cpsat-fixed": Setting(solvers.CPSAT, "search-fixed.mzn"),
    "cpsat-free": Setting(solvers.CPSAT, "search-fixed.mzn", free=True),
    "highs": Setting(solvers.HIGHS, "search-fixed.mzn"),
    "highs-noreason": Setting(
        solvers.HIGHS, "search-fixed.mzn", env={"MZN_MIP_BLACKBOX_REASONS": "none"}
    ),
}

LCG = ["chuffed-fixed", "chuffed-free", "huub-fixed", "huub-free", "cpsat-fixed", "cpsat-free"]
MAIN = ["gecode-fixed", *LCG]
IGP_MODELS = ["table", "pwl", "bb-pwl"]
SINE_MODELS = ["table", "pwl", "bb-sine", "bb-pwl"]

# The models HiGHS runs, per family. `highs` runs every plain model, since
# which one a MIP solver does best on is its own question, and every
# blackbox model; `highs-noreason` runs the blackbox models without
# explanations. The search file is ignored.
HIGHS_CELLS = {
    "igp": {"highs": IGP_MODELS, "highs-noreason": ["bb-pwl"]},
    "sine": {"highs": SINE_MODELS, "highs-noreason": ["bb-sine", "bb-pwl"]},
}

# The long run set: the study's second pass (study/common/make_pass2.py), the
# (instance, model) cells it reran at 300 s, per setting.
_GECODE_BOTH = [
    "15_70_A_50_A1-S10",
    "15_70_A_50_A3-S10",
    "15_70_A_50_C1-S10",
    "15_70_B_50_B1-S10",
    "15_90_B_50_A1-S10",
    "15_98_A_50_B1-S10",
    "15_98_B_50_C1-S10",
]
_CHUFFED_PWL = [
    "15_70_A_0_A1-S10",
    "15_70_A_50_A1-S10",
    "15_70_A_50_A3-S10",
    "15_70_A_50_C1-S1",
    "15_70_A_50_C1-S10",
    "15_70_B_50_B1-S10",
    "15_90_B_50_A1-S10",
    "15_98_A_50_B1-S1",
    "15_98_A_50_B1-S10",
    "15_98_B_50_C1-S10",
]
_HUUB_PWL = ["15_70_A_0_A1-S10", "15_70_A_50_C1-S1", "15_70_A_50_C1-S10", "15_98_A_50_B1-S10"]
_CPSAT_PWL = ["15_70_A_0_A1-S10", "15_70_A_50_C1-S1", "15_70_A_50_C1-S10"]
LONG: dict[str, list[tuple[str, str]]] = {
    "gecode-fixed": [(f"ari18r-{i}", m) for i in _GECODE_BOTH for m in ("pwl", "table")]
    + [("ari18r-15_70_A_50_C1-S1", "pwl"), ("ari18r-15_98_A_50_B1-S1", "pwl")]
    + [("ari18r-20_70_A_50_A1-S10", m) for m in ("bb-pwl", "table")]
    + [(f"sine-n18-T{t}-s1", m) for t in (2000, 20000) for m in ("pwl", "table")],
    "chuffed-fixed": [(f"ari18r-{i}", "pwl") for i in _CHUFFED_PWL]
    + [("ari18r-15_70_A_0_A1-S10", "bb-pwl")],
    "huub-free": [(f"ari18r-{i}", "pwl") for i in _HUUB_PWL]
    + [("ari18r-15_70_A_0_A1-S10", "bb-pwl")],
    "cpsat-free": [(f"ari18r-{i}", "pwl") for i in _CPSAT_PWL]
    + [("ari18r-15_70_A_0_A1-S10", "bb-pwl")],
}
# The like-for-like pairs the long run set compares: (configuration, plain, blackbox).
LONG_PAIRS = [
    ("gecode-fixed", "table", "bb-pwl"),
    ("gecode-fixed", "pwl", "bb-pwl"),
    ("chuffed-fixed", "pwl", "bb-pwl"),
    ("huub-free", "pwl", "bb-pwl"),
    ("cpsat-free", "pwl", "bb-pwl"),
]


# The final grid: per family, the locked (plain, blackbox) model keys of each
# configuration. Chosen from the preliminary run sets (60 s, ari15 20 s) by the
# analysis's best variant: most instances proved, ties broken by mean PAR2.
FINAL_LIMIT_S = 300
FINAL_MODELS: dict[str, dict[str, tuple[str, str]]] = {
    # IGP-18. bb-pwl is the only blackbox.
    "ari18r": {
        # table proves 2, pwl 0. At 300 s (long run set) pwl proves one that table does
        # not, at 298 s: too close to the limit to overturn the 60 s result.
        "gecode-fixed": ("table", "bb-pwl"),
        # table proves 1, pwl 0, and pwl proves none of its reruns at 300 s.
        "chuffed-fixed": ("table", "bb-pwl"),
        # Neither proves any (a tie); as chuffed-fixed, and table finds the better tour on all 13.
        "chuffed-free": ("table", "bb-pwl"),
        # Neither proves any (a tie); pwl finds a tour on 12 instances, table on 8.
        "huub-fixed": ("pwl", "bb-pwl"),
        # Neither proves any (a tie); pwl finds a tour on all 13, table on 8.
        "huub-free": ("pwl", "bb-pwl"),
        # Neither proves any (a tie); table exceeds the memory cap on 5 instances, pwl on none.
        "cpsat-fixed": ("pwl", "bb-pwl"),
        # Neither proves any (a tie); table exceeds the memory cap on 4 instances, pwl on none.
        "cpsat-free": ("pwl", "bb-pwl"),
        # LNS proves nothing, so no evidence; as gecode-fixed, whose fixed-search runs
        # the lns analysis compares with.
        "gecode-lns": ("table", "bb-pwl"),
    },
    # IGP-15: pwl proves all 6 everywhere, table 2 to 6 and never with a lower PAR2.
    # bb-pwl is the only blackbox.
    "ari15": {s: ("pwl", "bb-pwl") for s in MAIN},
    # Sine: table proves at least as many as pwl everywhere, with a lower PAR2 where both
    # prove one. bb-sine proves as many as bb-pwl everywhere, with a lower PAR2 except
    # with chuffed-fixed.
    "sine": {
        "gecode-fixed": ("table", "bb-sine"),
        # bb-pwl's PAR2 is lower by under 1 ms (one proof, same nodes): a tie, so bb-sine
        # as chuffed-free.
        "chuffed-fixed": ("table", "bb-sine"),
        "chuffed-free": ("table", "bb-sine"),
        "huub-fixed": ("table", "bb-sine"),
        "huub-free": ("table", "bb-sine"),
        "cpsat-fixed": ("table", "bb-sine"),
        # Neither plain model proves any (a tie); as cpsat-fixed.
        "cpsat-free": ("table", "bb-sine"),
    },
}


# HiGHS's final grid: per family, the locked (plain, blackbox) model keys under `highs`;
# `highs-noreason` runs the blackbox. Chosen from the preliminary HiGHS run sets (60 s,
# ari15 20 s, on one machine shared with other runs), in which no HiGHS configuration
# proves any instance. Plain table and pwl each find a tour on 1 of the 22 instances;
# bb-pwl finds a tour on 15 with explanations and 12 without, and with explanations ends
# with the better tour on most instances where both find one. The ablation stays in the
# grid because the explanations changed the result.
HIGHS_FINAL: dict[str, tuple[str, str]] = {
    # IGP-18: neither plain model finds a tour. The tie is broken for pwl, the conventional
    # MIP formulation of a piecewise-linear function. bb-pwl is the only blackbox.
    "ari18r": ("pwl", "bb-pwl"),
    # IGP-15: table and pwl each find a tour on one instance and prove none (a tie),
    # broken for pwl as on IGP-18. bb-pwl is the only blackbox.
    "ari15": ("pwl", "bb-pwl"),
    # Sine: neither plain model finds a tour; pwl as on IGP. bb-sine and bb-pwl end with
    # identical tours (1113, 1101, 10725), so bb-sine, as the final grid locks on sine.
    "sine": ("pwl", "bb-sine"),
}

# The instances of HiGHS's final grid, a subset of the final grid's that spans what HiGHS
# reaches in the preliminary runs.
HIGHS_FINAL_INSTANCES: dict[str, list[str]] = {
    "ari18r": [
        # Both S1 instances, where bb-pwl finds its shortest tours (928 and 671 with
        # explanations, 905 and 681 without).
        "ari18r-15_70_A_50_C1-S1",
        "ari18r-15_98_A_50_B1-S1",
        # S10 with a tour: where explanations shorten bb-pwl's tour most (4944 against 5772
        # without), and a wide-window instance where only bb-pwl with explanations finds one.
        "ari18r-15_70_A_50_A1-S10",
        "ari18r-15_70_A_0_A1-S10",
        # S10 without a tour from any HiGHS configuration: the 20-customer counterpart of
        # ari18r-15_70_A_50_A1-S10.
        "ari18r-20_70_A_50_A1-S10",
    ],
    # The two instances where a plain model finds a tour (table on the first, pwl on the
    # second); bb-pwl finds a tour on both and on no other.
    "ari15": ["ari15-40_70_A_A1-S1", "ari15-40_98_B_A1-S1"],
    # All of them: every blackbox configuration finds a tour on each.
    "sine": ["sine-n16-T2000-s1", "sine-n18-T2000-s1", "sine-n18-T20000-s1"],
}


def grid(instances: list[str], models: list[str], settings: list[str]) -> bench.Cells:
    """Every instance with every model, for each setting."""
    rows = [(i, m) for i in instances for m in models]
    return {s: list(rows) for s in settings}


class MznRun(NamedTuple):
    """One mzn-bench run: every row with every setting."""

    rows: list[tuple[str, str]]
    settings: list[str]
    models: list[str]  # recorded in run.json: the run set's models, or none when split


def mzn_runs(name: str, spec: RunSet, split: bool = False) -> dict[str, MznRun]:
    """The mzn-bench runs of a run set, by name.

    mzn-bench crosses every instance row with every configuration, so a run
    set whose settings all have the same rows is one mzn-bench run, named
    after the run set. Otherwise, or with `split`, each setting is a run of
    its own, named <run set>/<setting>.
    """
    rows = list(spec.cells.values())
    if not split and all(r == rows[0] for r in rows):
        models = list(dict.fromkeys(m for _, m in rows[0]))
        return {name: MznRun(rows[0], list(spec.cells), models)}
    return {f"{name}/{s}": MznRun(r, [s], []) for s, r in spec.cells.items()}


def suite_instances(family: str) -> list[str]:
    sel = json.loads(SELECTION.read_text())
    if family == "sine":
        return [f"sine-n{n}-T{t}-s{seed}" for n, t, seed in sel["sine"]]
    return [f"{family}-{raw}-S{s}" for raw, scales in sel[family] for s in scales]


def wide_instances() -> list[str]:
    """The ari18r instances with beta = 0, the widest windows (the raw name's fourth field)."""
    return [name for name in suite_instances("ari18r") if name.split("-")[1].split("_")[3] == "0"]


def highs_grid(instances: list[str], kind: str) -> bench.Cells:
    """The HiGHS cells of a family: every instance with each setting's models."""
    return {s: [(i, m) for i in instances for m in ms] for s, ms in HIGHS_CELLS[kind].items()}


def run_sets() -> dict[str, RunSet]:
    sel = json.loads(SELECTION.read_text())
    ari18r = suite_instances("ari18r")
    wide = wide_instances()
    return {
        "ari18r": RunSet(grid(ari18r, IGP_MODELS, MAIN), 60),
        "ari15": RunSet(grid(suite_instances("ari15"), IGP_MODELS, MAIN), 20),
        "sine": RunSet(grid(suite_instances("sine"), SINE_MODELS, MAIN), 60),
        "lns": RunSet(grid(wide, IGP_MODELS, ["gecode-lns"]), 60),
        "coarse": RunSet(grid(sel["coarse"], ["bb-pwl-coarse"], LCG), 60),
        "long": RunSet(LONG, 300),
        "highs-ari18r": RunSet(highs_grid(ari18r, "igp"), 60),
        "highs-ari15": RunSet(highs_grid(suite_instances("ari15"), "igp"), 20),
        "highs-sine": RunSet(highs_grid(suite_instances("sine"), "sine"), 60),
    }


def locked(instances: list[str], family: str, settings: list[str]) -> bench.Cells:
    """Every instance with the locked plain and blackbox model of each setting."""
    return {s: [(i, m) for i in instances for m in FINAL_MODELS[family][s]] for s in settings}


def final_run_sets() -> dict[str, RunSet]:
    """The final grid: the run sets of run_sets() without long or HiGHS, locked and at 300 s."""
    sel = json.loads(SELECTION.read_text())
    # The coarse ablation is against bb-pwl, so it runs where bb-pwl is locked.
    coarse = [s for s in LCG if FINAL_MODELS["ari18r"][s][1] == "bb-pwl"]
    cells = {
        "ari18r": locked(suite_instances("ari18r"), "ari18r", MAIN),
        "ari15": locked(suite_instances("ari15"), "ari15", MAIN),
        "sine": locked(suite_instances("sine"), "sine", MAIN),
        "lns": locked(wide_instances(), "ari18r", ["gecode-lns"]),
        "coarse": grid(sel["coarse"], ["bb-pwl-coarse"], coarse),
    }
    return {name: RunSet(c, FINAL_LIMIT_S) for name, c in cells.items()}


def highs_final_run_sets() -> dict[str, RunSet]:
    """HiGHS's final grid: the HiGHS run sets, locked, on HIGHS_FINAL_INSTANCES and at 300 s."""
    out = {}
    for family, (plain, bb) in HIGHS_FINAL.items():
        instances = HIGHS_FINAL_INSTANCES[family]
        cells = {
            "highs": [(i, m) for i in instances for m in (plain, bb)],
            "highs-noreason": [(i, bb) for i in instances],
        }
        out[f"highs-{family}"] = RunSet(cells, FINAL_LIMIT_S)
    return out


def instance_dir(name: str) -> Path:
    return GENERATED / name.split("-")[0]


def write_instance_list(rows: list[tuple[str, str]], path: Path, directory=instance_dir) -> None:
    """One row per (instance, model key), with absolute paths."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for name, key in rows:
            stem = directory(name) / name
            m = MODELS[key]
            model = ":".join(str(HERE / f) for f in m.files)
            data = f"{stem}.dzn:{stem}{m.data}"
            w.writerow([name, model, data])


def model_key(model_field: str) -> str:
    """The MODELS key of an instance row's `model` column."""
    names = tuple(Path(p).name for p in model_field.split(":") if p)
    for key, m in MODELS.items():
        if tuple(Path(f).name for f in m.files) == names:
            return key
    raise KeyError(f"no model with files {names}")


def configurations(names: list[str], run_dir: Path) -> list[Configuration]:
    out = []
    for name in names:
        s = SETTINGS[name]
        out.append(
            Configuration(
                name=name,
                solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=s.env),
                free_search=s.free,
                other_flags=dict(s.flags),
                extra_model_files=[MODELS_DIR / s.search],
            )
        )
    return out


def run(
    run_set: str,
    spec: MznRun,
    timeout_s: int,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    directory=instance_dir,
) -> None:
    instances = out_dir / "instances.csv"
    write_instance_list(spec.rows, instances, directory)
    bench.run(
        instances=instances,
        base=HERE,
        configurations=configurations(spec.settings, out_dir),
        out_dir=out_dir,
        timeout=timedelta(seconds=timeout_s),
        job_name=f"transitions-{run_set}",
        mem_cap_mb=MEM_CAP_MB,
        slurm=slurm,
        jobs=jobs,
        dry_run=dry_run,
        extra={"run_set": run_set, "models": spec.models},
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
        from transitions import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo, split = bench.gaps(sets, done), True
    elif args.run_set == "final":
        todo, split = final_run_sets(), False
    elif args.run_set == "final-highs":
        todo, split = highs_final_run_sets(), False
    else:
        todo = {name: sets[name] for name in (sets if args.run_set == "all" else [args.run_set])}
        split = False

    for set_name, spec in todo.items():
        for name, mzn in mzn_runs(set_name, spec, split).items():
            missing = sorted(
                {i for i, _ in mzn.rows if not (instance_dir(i) / f"{i}.json").exists()}
            )
            if missing:
                raise SystemExit(f"{missing[0]} is not built: run make_instances.py first")
            n, k = len(mzn.rows), len(mzn.settings)
            print(f"==> {name}: {n} rows x {k} configurations, {spec.timeout_s} s")
            run(
                name.replace("/", "-"),
                mzn,
                spec.timeout_s,
                RESULTS / args.name / name,
                slurm=args.slurm,
                jobs=args.jobs,
                dry_run=args.dry_run,
            )


if __name__ == "__main__":
    main()
