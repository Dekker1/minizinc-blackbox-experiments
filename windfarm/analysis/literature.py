"""Compare our wind farm results against the published IEA37 Case Study 1 entries.

This is the comparison the case study exists to support: every submission
optimised the *same* objective, and our oracle reproduces that objective's
baseline AEPs to the digit (tests/test_windfarm.py), so the numbers are directly
comparable without reimplementing anybody's algorithm.

    uv run python -m analysis.literature results/windfarm/validated.csv

Read the caveats printed at the bottom before quoting any of this. The important
one: every published entry optimised *continuous* turbine coordinates, while we
choose from a fixed candidate set. Discretisation can only lose energy relative
to an unrestricted optimum over the same site, so beating a continuous entrant
means beating it despite a handicap -- and losing to one does not separate
"worse search" from "coarser grid".
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# AEP in MWh from Baker, Stanley, Thomas, Ning & Dykes, "Best Practices for Wake
# Model and Optimization Algorithm Selection in Wind Farm Layout Optimization",
# AIAA SciTech 2019 (NREL/CP-5000-72935), Case Study 1.
#
# "grad" is the study's own G / GF column: G used analytic or adjoint gradients
# of the wake model, GF did not. That distinction is the whole point here -- a
# blackbox interface can only host the GF ones, and even then not all of them
# (see FINDINGS.md #23).
PUBLISHED = [
    ("SNOPT+WEC",                  "G",  {16: 418924.41, 36: 863676.30, 64: 1513311.19}),
    ("fmincon",                    "G",  {16: 414141.29, 36: 820394.24, 64: 1336164.55}),
    ("SNOPT",                      "G",  {16: 412251.19, 36: 846357.81, 64: 1445967.38}),
    ("SNOPT",                      "G",  {16: 411182.22, 36: 844281.16, 64: 1476689.66}),
    ("Preconditioned SQP",         "G",  {16: 409689.44, 36: 849369.79, 64: 1506388.42}),
    ("Multistart interior-point",  "G",  {16: 408360.78, 36: 851631.93, 64: 1480850.98}),
    ("Full pseudo-gradient",       "GF", {16: 402318.76, 36: 828745.60, 64: 1455075.61}),
    ("Basic genetic algorithm",    "GF", {16: 392587.86, 36: 777475.78, 64: 1332883.43}),
    ("Simple particle swarm",      "GF", {16: 388758.36, 36: 776000.14, 64: 1364943.01}),
    ("Simple pseudo-gradient",     "GF", {16: 388342.70, 36: 813544.21, 64: 1422268.71}),
]

# The layout the case study provides as a starting point, and the reference for
# its "% improvement" column.
PROVIDED_LAYOUT = {16: 366941.57, 36: 737883.10, 64: 1294974.30}

SCALE = 100  # our objective is MWh * SCALE (bb/windfarm.py)


def turbine_count(instance: str, models_dir: Path) -> int | None:
    """How many turbines an instance places, from its own data rather than its name."""
    path = models_dir / f"{instance}.json"
    if path.exists():
        return int(json.loads(path.read_text())["n_turbines"])
    match = re.search(r"wf-(\d+)-", instance)
    return int(match.group(1)) if match else None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("validated_csv", type=Path)
    p.add_argument("--models", type=Path, default=None)
    args = p.parse_args()

    root = Path(__file__).resolve().parent.parent
    models_dir = args.models or root / "models" / "windfarm"

    df = pd.read_csv(args.validated_csv)
    df = df[df.validated.notna()].copy()
    if df.empty:
        raise SystemExit(f"{args.validated_csv} has no validated objectives")
    df["turbines"] = df.instance.map(lambda i: turbine_count(i, models_dir))
    df["aep"] = df.validated / SCALE

    for n in sorted(x for x in df.turbines.dropna().unique()):
        n = int(n)
        if n not in PROVIDED_LAYOUT:
            print(f"\n=== {n} turbines: not an IEA37 case study size, skipping ===")
            continue

        subset = df[df.turbines == n]
        # Best over instances *and* seeds: several candidate-set granularities of
        # the same site are all valid attempts at the same physical problem.
        ours = subset.groupby("configuration").aep.max().sort_values(ascending=False)

        rows = [(name, grad, aep[n], "published") for name, grad, aep in PUBLISHED]
        rows += [(c, "GF", v, "ours") for c, v in ours.items()]
        rows.append(("(provided layout)", "-", PROVIDED_LAYOUT[n], "published"))
        table = pd.DataFrame(rows, columns=["method", "grad", "aep_mwh", "source"])
        table["vs_provided_%"] = (
            (table.aep_mwh - PROVIDED_LAYOUT[n]) / PROVIDED_LAYOUT[n] * 100
        )
        table = table.sort_values("aep_mwh", ascending=False).reset_index(drop=True)

        best_gf = max(a[n] for _, g, a in PUBLISHED if g == "GF")
        best_any = max(a[n] for _, _, a in PUBLISHED)
        best_ours = ours.max() if not ours.empty else float("nan")

        print(f"\n=== {n} turbines ===")
        print(table.to_string(index=False, float_format=lambda v: f"{v:,.2f}"))
        print(
            f"\n  ours best {best_ours:,.2f}"
            f" | vs best gradient-free {best_ours - best_gf:+,.2f} "
            f"({(best_ours - best_gf) / best_gf * 100:+.2f}%)"
            f" | vs best overall {best_ours - best_any:+,.2f} "
            f"({(best_ours - best_any) / best_any * 100:+.2f}%)"
        )

    print("""
Caveats, all of which belong next to these numbers in the paper:

  * Every published entry optimised CONTINUOUS coordinates; we choose from a
    fixed candidate set. Restricting to a grid cannot beat an unrestricted
    optimum over the same site, so a win here is a win despite a handicap, and a
    loss does not distinguish a worse search from a coarser grid.
  * The gradient-based entries (G) are not blackbox methods and are not
    reachable through this interface at all -- they differentiate the wake
    model. The best gradient-free entry, the full pseudo-gradient, is also not
    reachable: it needs per-turbine per-direction losses and per-pair blame
    fractions, not a scalar AEP. See FINDINGS.md #23.
  * "ours" is the best over candidate-set granularities and seeds for that
    turbine count, which is a multistart in all but name. The published entries
    are multistarts too -- the winner ran 200 optimisations from randomised
    starts -- so the comparison is like for like, but it is not a single-run
    number and should not be quoted as one.
  * These are published results, not reruns. Nothing here was re-executed on our
    hardware, our time limit, or our evaluation budget, so this compares
    solution quality only -- never speed or cost.
  * Two entries in the case-study repository (par11, par12) post-date the paper
    and are absent from its tables; par12 exceeds every number above. They are
    excluded here because their provenance is undocumented.
""")


if __name__ == "__main__":
    main()
