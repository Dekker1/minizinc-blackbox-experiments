#!/usr/bin/env python3
"""Run the automatic LP relaxation on the model families, locally or on SLURM.

    uv run python lp-auto/bench.py --name prelim --sets cb1 gap12 main --time-limit 60
    uv run python lp-auto/bench.py --name try --dry-run
    uv run python lp-auto/bench.py --final --name final-auto --slurm

The families are those of ../lp-relaxation (multidimensional knapsack and
generalised assignment, `instances/published.py prepare`) and
../planning-scheduling (`instances/hooker.py prepare`), on the same instances.
Each has a hand-written LP blackbox, so the automatic LP can be held against
the plain model, the strongest plain model, and the LP written by hand. The
model keys (KEYS):

- `plain`, `rootcut`, `hand`: the source experiment's `plain`, `rootcut`
  and LP model without the root cut (`lp-noroot` in lp-relaxation, `lp` in
  planning-scheduling). Their rows are built by the source experiment's own
  bench.py, so they are the same runs as there.
- `auto`: the annotated copy in models/ with --lp-relax. Every constraint
  goes into the LP. The copy compiles to its original's FlatZinc without the
  flag (tests/test_models.py), so `auto` against `plain` changes only the LP.
- `autoadapt`: `auto` with the propagator's adaptive back-off.
- `matched`: the copy with --lp-relax and `default=exclude`, so the LP has
  only the rows the copy marks `lp_include`: those of the hand-written LP.
  Against `hand` it isolates what the automatic path costs, the side
  compilation and the propagator, for the same LP.
- `relax`, `relaxadapt`: `auto` and `autoadapt` with the relaxation library
  (`lp-relax-options relax`), which replaces the linearisation of scheduling
  constraints by energy rows and leaves out diffn and lexicographic orderings.

--final runs the final grid (FINAL_*): only the automatic keys, at 300 s,
on a subset of the source experiments' final grids, whose rootcut and
hand-written LP runs analysis.py --import reads.

The flags differ between keys, and mzn-bench sets flags per configuration, so
each solver setting (SETTINGS) has one configuration per flag set: `<setting>`
runs plain, rootcut and hand, and `<setting>-<key>` runs each automatic key.
Every model keeps its plain model's search annotations, and the free settings
let the solver ignore them. The search data, the random seed and the threads
follow the source experiment, so that `plain`, `rootcut` and `hand` stay
importable from it: Gecode runs planning-scheduling with its `jobs` search,
and planning-scheduling runs with seed 1.

Instances: --sets names sets of either family (lp-relaxation: cb1..cb9,
mknap1, mknap2, gap1..gap12, gapa..gapd; planning-scheduling: main, e35j7,
e40j8, e45j9, crosscheck, all). The default is every lp-relaxation instance
with at most 1000 LP columns (lp-relaxation's limit for the hand-written
blueprint) and planning-scheduling's default sets. The limit is 180 s,
compilation included, with an 8 GB cap.

Raw results go to lp-auto/results/<name>/<family>/<configuration>/, with
<family> lp-relaxation or planning-scheduling. analysis.py reads them. With
--slurm, set BB_SLURM_PARTITION and/or BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from mzn_bench import Configuration

from common import bench, solvers

MODELS_DIR = HERE / "models"
RESULTS = HERE / "results"
MEM_CAP_MB = 8_000
TIMEOUT_S = 180
# The call counters of both libraries: lp_bb (hand) and lp_relax (automatic).
STATS_ENV = {"LP_BB_STATS": "1", "LP_RELAX_STATS": "1"}


def _load(experiment: str):
    """An experiment's bench.py, under its own module name (all are named bench).

    Its directory and instances/ hold the modules it imports (lpstats, published,
    hooker, validate, ...). They are on sys.path only while it loads, and leave
    sys.modules after it: their names are generic, and the other experiment and
    the challenge harness have modules of the same names. The loaded module
    keeps its own references to them.
    """
    path = ROOT / experiment / "bench.py"
    saved, before = list(sys.path), set(sys.modules)
    sys.path[:0] = [str(path.parent), str(path.parent / "instances")]
    try:
        spec = importlib.util.spec_from_file_location(experiment.replace("-", "_") + "_bench", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = saved
        for name in set(sys.modules) - before - {spec.name}:
            file = getattr(sys.modules[name], "__file__", None) or ""
            if Path(file).is_relative_to(path.parent):
                del sys.modules[name]
    return module


lp_bench = _load("lp-relaxation")
ps_bench = _load("planning-scheduling")
FAMILIES = {"lp-relaxation": lp_bench, "planning-scheduling": ps_bench}


@dataclass(frozen=True)
class Key:
    """A model key: the source experiment's model key, or the copy with these compiler flags."""

    source: dict[str, str]  # family -> model key there (empty for the automatic keys)
    flags: dict[str, object]
    description: str


KEYS = {
    "plain": Key({"lp-relaxation": "plain", "planning-scheduling": "plain"}, {}, "plain model"),
    "rootcut": Key(
        {"lp-relaxation": "rootcut", "planning-scheduling": "rootcut"},
        {},
        "plain model with the root cut",
    ),
    "hand": Key(
        {"lp-relaxation": "lp-noroot", "planning-scheduling": "lp"},
        {},
        "hand-written LP blackbox, no root cut",
    ),
    "auto": Key({}, {"lp-relax": True}, "automatic LP of the whole model"),
    "autoadapt": Key(
        {}, {"lp-relax": True, "lp-relax-options": "adapt"}, "automatic LP, adaptive back-off"
    ),
    "matched": Key(
        {},
        {"lp-relax": True, "lp-relax-options": "default=exclude"},
        "automatic LP of the hand-written LP's rows",
    ),
    "relax": Key(
        {}, {"lp-relax": True, "lp-relax-options": "relax"}, "automatic LP, relaxation library"
    ),
    "relaxadapt": Key(
        {},
        {"lp-relax": True, "lp-relax-options": "relax,adapt"},
        "automatic LP, relaxation library, adaptive back-off",
    ),
}
PLAIN_KEYS = [k for k, v in KEYS.items() if not v.flags]
AUTO_KEYS = [k for k, v in KEYS.items() if v.flags]

# Gecode 6.6.2 ignores free search (-f), so it has no free setting.
SETTINGS = ["gecode", "chuffed", "chuffed-free", "huub", "huub-free", "cpsat", "cpsat-free"]
# CP-SAT has an LP relaxation of its own: spot checks only (--settings cpsat cpsat-free).
DEFAULT_SETTINGS = ["gecode", "chuffed", "chuffed-free", "huub", "huub-free"]


# The final grid (--final), at FINAL_TIMEOUT_S: only the automatic side. The plain
# models and the hand-written LP are in the source experiments' own final grids
# (rootcut and lp in both, FINAL_MODELS there), and analysis.py --import reads those
# runs instead of repeating them. lp-relaxation's final grid has the hand-written LP
# with the root cut only, so `hand` (without it) runs here, as matched's reference.
FINAL_TIMEOUT_S = 300
# Gecode has fixed search only. Chuffed and Huub take free search, which in the
# preliminary family runs proved at least as many instances as fixed search under
# every key (GAP: matched 2 and 3 with free search, 0 with fixed).
FINAL_SETTINGS = ["gecode", "chuffed-free", "huub-free"]
# autoadapt over auto: on GAP types A to D its solve time is 0.12 to 0.16 of auto's,
# and on the knapsack its time is within 7 % of auto's. relaxadapt on
# planning-scheduling: the relaxation library cuts the LP from 20500 rows to 187 with
# the same root bound, where auto's LP is 15k to 62k rows and proves 1 of 8.
FINAL_KEYS = {
    "lp-relaxation": ["autoadapt", "matched", "hand"],
    "planning-scheduling": ["relaxadapt", "matched"],
}
# A subset of each source experiment's final grid, from easy to out of reach at
# 300 s: knapsack (mknap1, mknap2, Chu and Beasley at each size), GAP (small,
# medium and large OR-Library sets, types A and D), and planning-scheduling's main
# set across its sizes.
FINAL_INSTANCES = {
    "lp-relaxation": [
        "mknap1-07", "weing8", "weish30", "pb7", "cb1-01", "cb5-11", "cb9-21",
        "gap1-1", "gap8-1", "gap12-1", "gapa-1", "gapd-1",
    ],
    "planning-scheduling": ["c24j3m1", "de24j3m1", "df26j3m1", "e35j7m1", "e40j8m1", "e50j10m1"],
}  # fmt: skip


def configuration_name(setting: str, key: str) -> str:
    return setting if not KEYS[key].flags else f"{setting}-{key}"


def key_of(family: str, configuration: str, model_field: str, data_field: str) -> str:
    """The KEYS key of a result: from the configuration, or the source's model key."""
    for key in AUTO_KEYS:
        if configuration.endswith(f"-{key}"):
            return key
    source = FAMILIES[family].model_key(model_field, data_field)
    for key in PLAIN_KEYS:
        if KEYS[key].source[family] == source:
            return key
    raise KeyError(f"{family} model key {source} is not one of {PLAIN_KEYS}")


def instances(sets: list[str] | None, names: list[str] | None) -> dict[str, list]:
    """The instances of each family: lp-relaxation problem dicts, planning-scheduling names."""
    lp_sets = {p["set"] for p in lp_bench.published.problems()}
    ps_sets = set(ps_bench.SETS)
    unknown = [s for s in sets or [] if s not in lp_sets | ps_sets]
    if unknown:
        raise SystemExit(
            f"unknown sets {unknown}: lp-relaxation {sorted(lp_sets)}, "
            f"planning-scheduling {sorted(ps_sets)}"
        )
    if sets is None and names is None:
        lp, ps = lp_bench.grid_instances()[0], ps_bench.select(ps_bench.DEFAULT_SETS)
    else:
        chosen = [s for s in sets or [] if s in lp_sets]
        lp = lp_bench.grid_instances(chosen)[0] if chosen else []
        ps = ps_bench.select([s for s in sets or [] if s in ps_sets])
        if names:
            known = {p["name"]: p for p in lp_bench.grid_instances()[0]}
            lp += [known[n] for n in names if n in known and known[n] not in lp]
            ps += [n for n in names if n in set(ps_bench.hooker.names()) and n not in ps]
    missing = [p["name"] for p in lp if not lp_bench.published.path_of(p["name"]).exists()]
    missing += [n for n in ps if not ps_bench.hooker.path_of(n).exists()]
    if missing:
        raise SystemExit(
            f"{len(missing)} instances missing (e.g. {missing[0]}): run "
            "lp-relaxation/instances/published.py prepare and "
            "planning-scheduling/instances/hooker.py prepare"
        )
    return {"lp-relaxation": lp, "planning-scheduling": ps}


def row(family: str, instance, key: str, setting: str) -> list[str]:
    """One mzn-bench instance row (problem, model, data_file) with absolute paths."""
    k = KEYS[key]
    if family == "lp-relaxation":
        p = instance
        dzn = lp_bench.published.path_of(p["name"])
        if k.source:
            return [
                p["name"],
                lp_bench.model_files(p, k.source[family]),
                lp_bench.data_files(dzn, k.source[family]),
            ]
        model = MODELS_DIR / lp_bench.base_model(p)
        return [p["name"], str(model), lp_bench.data_files(dzn, "plain")]
    name = instance
    dzn, cut = ps_bench.hooker.path_of(name), ps_bench.hooker.rootcut_path_of(name)
    if k.source:
        source = k.source[family]
        return [name, ps_bench.model_files(source), ps_bench.data_files(dzn, cut, source, setting)]
    return [name, str(MODELS_DIR / "ps.mzn"), ps_bench.data_files(dzn, cut, "plain", setting)]


def configuration(family: str, setting: str, key: str, run_dir: Path) -> Configuration:
    """The source experiment's configuration of the setting, with the key's flags."""
    source = FAMILIES[family]
    s = source.SETTINGS[setting]
    name = configuration_name(setting, key)
    solver = solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=STATS_ENV)
    return Configuration(
        name=name,
        solver=solver,
        free_search=s.free,
        random_seed=getattr(source, "SEED", None),
        other_flags=dict(KEYS[key].flags),
    )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--sets", nargs="+", help="instance sets of either family (default above)")
    p.add_argument("--instances", nargs="+", help="these instances too, e.g. cb1-01 e35j7m1")
    p.add_argument("--settings", nargs="+", choices=SETTINGS, default=DEFAULT_SETTINGS)
    p.add_argument("--keys", nargs="+", choices=list(KEYS), default=list(KEYS))
    p.add_argument("--time-limit", type=int, help="seconds (default 180)")
    p.add_argument(
        "--final",
        action="store_true",
        help="the final grid: FINAL_INSTANCES, FINAL_SETTINGS and FINAL_KEYS at 300 s",
    )
    bench.add_run_arguments(p)
    args = p.parse_args()

    if args.final:
        if args.sets or args.instances or args.time_limit or args.keys != list(KEYS):
            p.error("the final grid's instances, keys and limit are fixed (FINAL_*)")
        names = [n for family in FINAL_INSTANCES.values() for n in family]
        chosen = instances([], names)
        settings = [
            s for s in FINAL_SETTINGS if s in args.settings or args.settings == DEFAULT_SETTINGS
        ]
        time_limit = FINAL_TIMEOUT_S
    else:
        chosen = instances(args.sets, args.instances)
        settings = args.settings
        time_limit = args.time_limit or TIMEOUT_S
    for family, insts in chosen.items():
        if not insts:
            continue
        keys = FINAL_KEYS[family] if args.final else args.keys
        for setting in settings:
            # plain, rootcut and hand: one configuration over a row per key. The automatic
            # keys: one row per instance, one configuration per key, since only flags differ.
            plain = [k for k in keys if k in PLAIN_KEYS]
            auto = [k for k in keys if k in AUTO_KEYS]
            runs = []  # (directory, rows, configuration keys, model keys)
            if plain:
                runs.append((setting, [(i, k) for i in insts for k in plain], plain[:1], plain))
            if auto:
                runs.append((f"{setting}-auto", [(i, auto[0]) for i in insts], auto, auto))
            for name, rows, config_keys, models in runs:
                run_dir = RESULTS / args.name / family / name
                path = run_dir / "instances.csv"
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("w", newline="") as fh:
                    w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
                    w.writerow(["problem", "model", "data_file"])
                    for inst, key in rows:
                        w.writerow(row(family, inst, key, setting))
                print(
                    f"==> {family}/{name}: {len(rows)} rows x {len(config_keys)} "
                    f"({' '.join(models)}), {time_limit} s"
                )
                bench.run(
                    instances=path,
                    base=HERE,
                    configurations=[
                        configuration(family, setting, k, run_dir) for k in config_keys
                    ],
                    out_dir=run_dir,
                    timeout=timedelta(seconds=time_limit),
                    job_name=f"lp-auto-{args.name}-{family}-{name}",
                    mem_cap_mb=MEM_CAP_MB,
                    slurm=args.slurm,
                    jobs=args.jobs,
                    dry_run=args.dry_run,
                    extra={
                        "run_set": args.name,
                        "family": family,
                        "setting": setting,
                        "keys": models,
                        "timeout_s": time_limit,
                        "compiler": compiler_id(),
                    },
                )


def compiler_id() -> str:
    sys.path.insert(0, str(HERE / "challenge"))
    import inventory

    return inventory.compiler_id()


if __name__ == "__main__":
    main()
