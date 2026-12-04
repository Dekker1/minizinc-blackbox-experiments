#!/usr/bin/env python3
"""Write the instance lists and the per-instance bound files.

    uv run python make_instances.py            # the paper's set: *_alloc1 only
    uv run python make_instances.py --all      # all three allocations

For each objective, every jobshop instance in instances/dzn is paired with each
model (Spread: models/jobshop_spread.mzn, Gini: models/jobshop_gini.mzn) and a
generated .dzn that sets the horizon `end` and the bound `bnd`:

    MinDis  minimise dispersion, efficiency at least 80% of the best found
    MaxEff  maximise efficiency, dispersion at most a fixed bound

The bounds derive from reference values (makespan and best efficiency) from Ek
et al.'s CP 2022 experiments, in instances/reference_values.py. This is the
logic of create_instances.py from github.com/Dekker1/CP22-Extras (branch feat/bb),
with paths changed to this layout.

Writes instances/<objective>.csv and instances/bounds/<rule>/<name>_<rule>.dzn.
Paths in the CSVs are relative to this directory. bench.py makes them absolute.
"""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

from instances.reference_values import fndbnd, mkspan

ROOT = Path(__file__).resolve().parent
MODELS = {"spread": "models/jobshop_spread.mzn", "gini": "models/jobshop_gini.mzn"}


def bound(objective: str, measure: str, fnd: int, n_agents: int) -> tuple[str, int]:
    """(bound-file directory, bound value) for one instance."""
    if objective == "MinDis":
        return "MinDis", math.ceil(fnd * 0.8)
    if measure == "spread":
        return "MaxEffSpread", math.floor(((fnd / n_agents) * 0.2) ** 2)
    return "MaxEffGini", 2000


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--all", action="store_true",
                   help="include alloc2 and alloc3 (the paper uses alloc1 only)")
    args = p.parse_args()

    dzns = sorted((ROOT / "instances" / "dzn").glob("*.dzn"))
    for objective in ("MinDis", "MaxEff"):
        rows = []
        for measure, model in MODELS.items():
            for dzn in dzns:
                name = dzn.name
                if name not in mkspan or name not in fndbnd:
                    continue
                if not args.all and not name.endswith("_alloc1.dzn"):
                    continue
                n_agents = int(re.search(r"_(\d+)a_", name).group(1))
                rule, bnd = bound(objective, measure, fndbnd[name], n_agents)
                extra = ROOT / "instances" / "bounds" / rule / f"{dzn.stem}_{rule}.dzn"
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_text(f"end = {math.floor(mkspan[name] * 0.5)};\nbnd = {bnd};\n")
                data = f"{dzn.relative_to(ROOT).as_posix()}:{extra.relative_to(ROOT).as_posix()}"
                rows.append({"problem": f"jobshop-{measure}", "model": model, "data_file": data})

        out = ROOT / "instances" / f"{objective}.csv"
        with out.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["problem", "model", "data_file"], dialect="unix")
            w.writeheader()
            w.writerows(rows)
        print(f"{objective}: {len(rows)} instances -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
