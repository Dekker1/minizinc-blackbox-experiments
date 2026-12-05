#!/usr/bin/env python3
"""Run the transition experiment, locally or on SLURM.

    uv run python transitions/bench.py all --name prelim --jobs 4
    uv run python transitions/bench.py ari18r --name final --slurm
    uv run python transitions/bench.py sine --name try --dry-run
    uv run python transitions/bench.py gaps --name prelim --jobs 4

Six run sets, each with one time limit; `all` runs them one after another.
The first five are each one mzn-bench run (instances x configurations).

    ari18r   13 instances x {table, pwl, bb-pwl}            x MAIN    60 s
    ari15     6 instances x {table, pwl, bb-pwl}            x MAIN    20 s
    sine      3 instances x {table, pwl, bb-sine, bb-pwl}   x MAIN    60 s
    lns       the 2 ari18r instances with wide windows
                          x {table, pwl, bb-pwl}            x gecode-lns  60 s
    coarse    4 ari18r instances x {bb-pwl-coarse}          x LCG     60 s
    long      42 (instance, model) cells over four settings          300 s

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

An instance row of a run set is one instance with one model: mzn-bench's
`model` column holds the model files (with the reason blueprint for a
blackbox model) and `data_file` the data files that model reads. The search
is part of the configuration, as an extra model file. Instances come from
make_instances.py, which must have run first.

`gaps` runs only what the showcase study did not (study.py imports its runs
first): for each run set and configuration, the missing (instance, model)
rows at that run set's limit, as one mzn-bench run in
results/<name>/<run set>/<configuration>/.

Raw results go to transitions/results/<name>/<run set>/. analysis.py reads
them, with the imported runs. With --slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mzn_bench import Configuration

from common import bench, solvers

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


SETTINGS = {
    "gecode-fixed": Setting(solvers.GECODE, "search-fixed.mzn"),
    "gecode-lns": Setting(solvers.GECODE, "search-lns.mzn", flags={"restart": "luby"}),
    "chuffed-fixed": Setting(solvers.CHUFFED, "search-fixed.mzn"),
    "chuffed-free": Setting(solvers.CHUFFED, "search-fixed.mzn", free=True),
    "huub-fixed": Setting(solvers.HUUB, "search-fixed.mzn"),
    "huub-free": Setting(solvers.HUUB, "search-fixed.mzn", free=True),
    "cpsat-fixed": Setting(solvers.CPSAT, "search-fixed.mzn"),
    "cpsat-free": Setting(solvers.CPSAT, "search-fixed.mzn", free=True),
}

LCG = ["chuffed-fixed", "chuffed-free", "huub-fixed", "huub-free", "cpsat-fixed", "cpsat-free"]
MAIN = ["gecode-fixed", *LCG]
IGP_MODELS = ["table", "pwl", "bb-pwl"]
SINE_MODELS = ["table", "pwl", "bb-sine", "bb-pwl"]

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


@dataclass(frozen=True)
class RunSet:
    instances: list[str]
    models: list[str]
    settings: list[str]
    timeout_s: int
    # Explicit (instance, model) rows instead of instances x models.
    rows: list[tuple[str, str]] | None = None
    # Explicit rows per setting, instead of the same rows for every setting.
    cells: dict[str, list[tuple[str, str]]] | None = None

    def rows_of(self, setting: str) -> list[tuple[str, str]]:
        if self.cells is not None:
            return self.cells.get(setting, [])
        return self.rows or [(i, m) for i in self.instances for m in self.models]

    def split(self, name: str) -> dict[str, RunSet]:
        """The mzn-bench runs of this run set: itself, or one per setting if its cells differ."""
        if self.cells is None:
            return {name: self}
        return {
            f"{name}/{s}": RunSet(sorted({i for i, _ in rows}), [], [s], self.timeout_s, list(rows))
            for s, rows in self.cells.items()
        }


def suite_instances(family: str) -> list[str]:
    sel = json.loads(SELECTION.read_text())
    if family == "sine":
        return [f"sine-n{n}-T{t}-s{seed}" for n, t, seed in sel["sine"]]
    return [f"{family}-{raw}-S{s}" for raw, scales in sel[family] for s in scales]


def run_sets() -> dict[str, RunSet]:
    sel = json.loads(SELECTION.read_text())
    ari18r = suite_instances("ari18r")
    # beta = 0: the widest windows (the fourth field of the raw name).
    wide = [name for name in ari18r if name.split("-")[1].split("_")[3] == "0"]
    return {
        "ari18r": RunSet(ari18r, IGP_MODELS, MAIN, 60),
        "ari15": RunSet(suite_instances("ari15"), IGP_MODELS, MAIN, 20),
        "sine": RunSet(suite_instances("sine"), SINE_MODELS, MAIN, 60),
        "lns": RunSet(wide, IGP_MODELS, ["gecode-lns"], 60),
        "coarse": RunSet(sel["coarse"], ["bb-pwl-coarse"], LCG, 60),
        "long": RunSet(
            sorted({i for rows in LONG.values() for i, _ in rows}),
            sorted({m for rows in LONG.values() for _, m in rows}),
            list(LONG),
            300,
            cells=LONG,
        ),
    }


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


def gaps(
    sets: dict[str, RunSet], done: set[tuple[str, str, str, int]]
) -> dict[tuple[str, str], list]:
    """The runs of `sets` not in `done`, as (instance, model) rows per (run set, setting).

    `done` holds (instance, model, setting, limit in seconds): a run at one
    limit does not stand in for a run at another. mzn-bench crosses every
    instance row with every configuration, so the runs missing for one
    setting form one mzn-bench run of their own.
    """
    out: dict[tuple[str, str], list] = {}
    for name, spec in sets.items():
        for setting in spec.settings:
            rows = [
                (i, m)
                for i, m in spec.rows_of(setting)
                if (i, m, setting, spec.timeout_s) not in done
            ]
            if rows:
                out[(name, setting)] = rows
    return out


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
                solver=solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB),
                free_search=s.free,
                other_flags=dict(s.flags),
                extra_model_files=[MODELS_DIR / s.search],
            )
        )
    return out


def run(
    run_set: str,
    spec: RunSet,
    out_dir: Path,
    *,
    slurm: bool,
    jobs: int,
    dry_run: bool,
    timeout_s: float | None = None,
    directory=instance_dir,
) -> None:
    assert spec.cells is None, "split the run set first"
    rows = out_dir / "instances.csv"
    write_instance_list(spec.rows_of(spec.settings[0]), rows, directory)
    bench.run(
        instances=rows,
        base=HERE,
        configurations=configurations(spec.settings, out_dir),
        out_dir=out_dir,
        timeout=timedelta(seconds=timeout_s or spec.timeout_s),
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
    p.add_argument("run_set", choices=[*sets, "all", "gaps"])
    p.add_argument("--name", required=True, help="results go to results/<name>/<run set>/")
    p.add_argument("--slurm", action="store_true")
    p.add_argument("--jobs", type=int, default=1, help="local runs at a time")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    if args.run_set == "gaps":
        from transitions import study

        done = study.done()
        if not done:
            raise SystemExit(f"no imported runs in {study.RECORDS}: run study.py first")
        todo = {
            f"{name}/{setting}": RunSet(
                sets[name].instances, [], [setting], sets[name].timeout_s, rows
            )
            for (name, setting), rows in gaps(sets, done).items()
        }
    else:
        todo = {}
        for name in sets if args.run_set == "all" else [args.run_set]:
            todo |= sets[name].split(name)

    for name, spec in todo.items():
        missing = [i for i in spec.instances if not (instance_dir(i) / f"{i}.json").exists()]
        if missing:
            raise SystemExit(f"{missing[0]} is not built: run make_instances.py first")
        n_rows = len(spec.rows_of(spec.settings[0]))
        print(
            f"==> {name}: {n_rows} rows x {len(spec.settings)} configurations, {spec.timeout_s} s"
        )
        run(
            name.replace("/", "-"),
            spec,
            RESULTS / args.name / name,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
