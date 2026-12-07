#!/usr/bin/env python3
"""Run challenge instances with and without the automatic LP relaxation.

    uv run python lp-auto/challenge/bench.py --name screen --inventory all \\
        --years 2019 2020 2021 2022 2023 2024 2025 2026 --per-problem 2 --time-limit 60 --jobs 6
    uv run python lp-auto/challenge/bench.py --name final --inventory all --slurm

Each solver setting (SETTINGS) is one run set, with the configuration
`<setting>-plain` and one `<setting>-<variant>` per LP variant (VARIANTS,
--variants). They differ only in --lp-relax and its options, so every
instance row holds the runs the comparison needs, and the collector's
optimum check compares them directly. All use the model's own search
annotations; the free settings let the solver ignore them.

The instances are those the inventory (inventory.py, same --inventory name)
found the LP relaxation added for that solver (each compiles with its own
library). Instances whose LP is
not added need no run, since --lp-relax leaves them unchanged; the analysis
takes their class from the inventory. So does an instance whose LP
compilation alone takes longer than the time limit. An instance that appears
in several years (corpus.digest) runs once, under its earliest key.
--per-problem N keeps N of each problem's remaining instances, spread over
them by FlatZinc size (smallest, largest, and evenly between). Instances
whose LP compilation changed the CP model (inventory structure_changed) never
run: they are compiler defects, which the analysis reports. --years and --problems restrict further.

The time limit covers compilation too (the collector's solved_within_limit),
so the LP relaxation pays for its side compilation. The library's call
counters go to stderr (LP_RELAX_STATS), where the wrapper keeps them.

Raw results go to lp-auto/challenge/results/runs/<name>/<setting>/.
analysis.py reads them. With --slurm, set BB_SLURM_PARTITION and/or
BB_SLURM_NODELIST.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import corpus
import inventory
from mzn_bench import Configuration

from common import bench, solvers

RESULTS = HERE / "results" / "runs"
MEM_CAP_MB = 8_000
TIMEOUT_S = 300
LP_ENV = {"LP_RELAX_STATS": "1"}


@dataclass(frozen=True)
class Setting:
    solver: str
    free: bool
    inventory_solver: str  # the inventory rows (inventory.SOLVERS) that select the instances


# Gecode 6.6.2 ignores free search (-f), so it has no free setting.
SETTINGS = {
    "gecode": Setting(solvers.GECODE, False, "gecode"),
    "chuffed": Setting(solvers.CHUFFED, False, "chuffed"),
    "chuffed-free": Setting(solvers.CHUFFED, True, "chuffed"),
    "huub": Setting(solvers.HUUB, False, "huub"),
    "huub-free": Setting(solvers.HUUB, True, "huub"),
    "cpsat": Setting(solvers.CPSAT, False, "cpsat"),
    "cpsat-free": Setting(solvers.CPSAT, True, "cpsat"),
}
# CP-SAT has its own LP relaxation, so it is expected to gain little: it gets spot checks
# (--settings cpsat cpsat-free with a small --per-problem), not the default sweep.
DEFAULT_SETTINGS = ["gecode", "chuffed", "chuffed-free", "huub", "huub-free"]
# Solvers whose config takes -p; every run is single-threaded.
TAKES_THREADS = {solvers.GECODE, solvers.CPSAT}

# The configurations of a setting: plain, and the LP variants. `lp` solves the
# LP on every call (the library's defaults); `lpadapt` adds the adaptive
# back-off (software/lp-relax/README.md), which skips calls after LP solves
# that changed nothing. `relax` and `relaxadapt` build the LP with the
# relaxation library (software/minizinc/share/minizinc/lp_relax): energy rows for
# the resources, no rows for lex orders and diffn. Select their instances from an
# inventory run with the same options (inventory.py --lp-options relax).
VARIANTS = {
    "plain": {},
    "lp": {"lp-relax": True},
    "lpadapt": {"lp-relax": True, "lp-relax-options": "adapt"},
    "relax": {"lp-relax": True, "lp-relax-options": "relax"},
    "relaxadapt": {"lp-relax": True, "lp-relax-options": "relax,adapt"},
}


def selected(
    inventory_name: str, solver: str, years, problems, per_problem, time_limit=None
) -> list[dict]:
    """The inventory rows of `solver` whose LP relaxation was added, after the filters."""
    path = inventory.RESULTS / inventory_name / "inventory.csv"
    if not path.exists():
        raise SystemExit(f"{path} is missing: run inventory.py run and summary first")
    with path.open(newline="") as fh:
        rows = [
            r
            for r in csv.DictReader(fh)
            if r["solver"] == solver and r["class"] == "added" and r["structure_changed"] != "True"
        ]
    stale = sorted({r["key"] for r in rows if r.get("compiler") != inventory.compiler_id()})
    if stale:
        raise SystemExit(
            f"{len(stale)} inventory rows (e.g. {stale[0]}) come from another compiler build: "
            "run inventory.py run and summary again"
        )
    if years:
        rows = [r for r in rows if int(r["year"]) in years]
    if problems:
        rows = [r for r in rows if r["problem"] in problems]
    rows.sort(key=lambda r: r["key"])
    # The same instance in several years runs once, under its first key.
    by_key = {i.key: i for i in corpus.instances(sorted({int(r["year"]) for r in rows}))}
    seen_digests: set[str] = set()
    unique = []
    for r in rows:
        d = corpus.digest(by_key[r["key"]])
        if d not in seen_digests:
            seen_digests.add(d)
            unique.append(r)
    rows = unique
    if time_limit is not None:
        # An instance whose LP compilation alone overruns the limit cannot be
        # solved in it; the analysis classes it from the inventory instead.
        rows = [r for r in rows if float(r["lp_wall_s"]) < time_limit]
    if per_problem:
        groups: dict[tuple[str, str], list[dict]] = {}
        for r in rows:
            groups.setdefault((r["year"], r["problem"]), []).append(r)
        rows = [r for g in groups.values() for r in spread(g, per_problem)]
        rows.sort(key=lambda r: r["key"])
    return rows


def spread(group: list[dict], n: int) -> list[dict]:
    """n instances spread evenly over the group ordered by plain FlatZinc size.

    Size stands in for difficulty, so a screen sees small and large instances
    of a problem instead of the first few names.
    """
    if len(group) <= n:
        return group
    ordered = sorted(group, key=lambda r: (float(r["plain_fzn_bytes"]), r["key"]))
    if n == 1:
        return [ordered[len(ordered) // 2]]
    return [ordered[round(i * (len(ordered) - 1) / (n - 1))] for i in range(n)]


def write_instance_list(rows: list[dict], path: Path) -> None:
    """mzn-bench's instance list; `problem` is year/problem/instance, the key."""
    by_key = {i.key: i for i in corpus.instances(sorted({int(r["year"]) for r in rows}))}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh, quoting=csv.QUOTE_ALL, lineterminator="\n")
        w.writerow(["problem", "model", "data_file"])
        for r in rows:
            inst = by_key[r["key"]]
            data = str(corpus.CORPUS / inst.data) if inst.data else ""
            model = str(corpus.CORPUS / inst.model)
            if r.get("compat") == "True":
                model = f"{inventory.COMPAT}:{model}"
            w.writerow([inst.key, model, data])


def configurations(setting: str, variants: list[str], run_dir: Path) -> list[Configuration]:
    s = SETTINGS[setting]
    out = []
    for mode in ["plain", *variants]:
        name = f"{setting}-{mode}"
        solver = solvers.wrapped_solver(s.solver, name, run_dir, MEM_CAP_MB, env=LP_ENV)
        flags = VARIANTS[mode]
        out.append(
            Configuration(
                name=name,
                solver=solver,
                free_search=s.free,
                processes=1 if s.solver in TAKES_THREADS else None,
                other_flags=flags,
            )
        )
    return out


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--inventory", required=True, help="the inventory.py run to select from")
    p.add_argument("--settings", nargs="+", choices=sorted(SETTINGS), default=DEFAULT_SETTINGS)
    p.add_argument(
        "--variants",
        nargs="+",
        choices=[v for v in VARIANTS if v != "plain"],
        default=["lp", "lpadapt"],
    )
    p.add_argument("--years", type=int, nargs="+")
    p.add_argument("--problems", nargs="+")
    p.add_argument("--per-problem", type=int, help="at most N instances per problem and year")
    p.add_argument(
        "--time-limit", type=int, default=TIMEOUT_S, help="seconds, compilation included"
    )
    bench.add_run_arguments(p)
    args = p.parse_args()
    corpus.check()

    for setting in args.settings:
        s = SETTINGS[setting]
        rows = selected(
            args.inventory,
            s.inventory_solver,
            args.years,
            args.problems,
            args.per_problem,
            args.time_limit,
        )
        if not rows:
            print(f"==> {setting}: no instances")
            continue
        relax = any("relax" in VARIANTS[v].get("lp-relax-options", "") for v in args.variants)
        if relax and not all("relax" in (r.get("lp_options") or "") for r in rows):
            raise SystemExit(
                f"--variants {' '.join(args.variants)} build the LP with the relaxation library, "
                f"but inventory {args.inventory} did not: select from an inventory run with "
                "--lp-options relax"
            )
        run_dir = RESULTS / args.name / setting
        instances = run_dir / "instances.csv"
        write_instance_list(rows, instances)
        n = 1 + len(args.variants)
        print(f"==> {setting}: {len(rows)} instances x {n}, {args.time_limit} s")
        bench.run(
            instances=instances,
            base=HERE,
            configurations=configurations(setting, args.variants, run_dir),
            out_dir=run_dir,
            timeout=timedelta(seconds=args.time_limit),
            job_name=f"lp-auto-challenge-{args.name}-{setting}",
            mem_cap_mb=MEM_CAP_MB,
            slurm=args.slurm,
            jobs=args.jobs,
            dry_run=args.dry_run,
            extra={
                "run_set": args.name,
                "setting": setting,
                "inventory": args.inventory,
                "variants": args.variants,
                "corpus_commit": corpus.COMMIT,
                "compiler": inventory.compiler_id(),
            },
        )


if __name__ == "__main__":
    main()
