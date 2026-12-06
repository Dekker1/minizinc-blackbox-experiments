#!/usr/bin/env python3
"""Seeded instance generator after Terekhov and Beck (JAIR 2008, Section 6.1).

    uv run python queueing/instances/generate.py prepare   # write instances/paper/ (not in git)
    uv run python queueing/instances/generate.py small     # rewrite instances/small/ (in git)
    uv run python queueing/instances/generate.py --check   # regenerate and compare with git
    uv run python queueing/instances/generate.py --list    # print both sets

The paper's 300 instances are not published. Its generator is: for each S in
{10, 20, ..., 100}, draw N uniformly from {2, ..., 38}, lambda from
{5, ..., 99}, mu from {1, ..., 49} and Bl from {1, ..., 4}, and keep the
combination if the largest policy (S - N, ..., S - 1) meets B >= Bl (the
instance is feasible), the smallest policy (0, ..., N - 1) does not (it would
be optimal) and the largest policy is not optimal, which holds exactly when
the next-largest policy (S - N - 1, S - N + 1, ..., S - 1) meets B >= Bl.
This script draws the same way from random.Random(f"{S}-{index}"), also
requiring N <= S - 1, Bl < N, and that the scaled Wq fits in 32 bits.

Sets:
- small: S in {6, 8, 10, 12}, 3 instances each (indices 1 to 3), N capped
  at S - 1; at most 924 policies each, for brute force and the cross-check.
  Committed in instances/small/.
- paper: S in {10, 20, ..., 100}, 30 instances each (indices 1 to 30), the
  size of the paper's set. Written to instances/paper/ by `prepare`;
  instances/paper.csv (committed) lists their parameters, and --check
  compares a fresh draw with it.

The instances with index 1 and 2 of the paper set are the 20 instances of
the prototype (blackbox-showcases/09-queueing-control).
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import random
import sys
from pathlib import Path

from queueing import evaluate as qm

HERE = Path(__file__).resolve().parent
SMALL = HERE / "small"
PAPER = HERE / "paper"
MANIFEST = HERE / "paper.csv"

LIMIT = 2**31 - 1

SETS = {
    "small": [(S, i) for S in (6, 8, 10, 12) for i in (1, 2, 3)],
    "paper": [(S, i) for S in range(10, 101, 10) for i in range(1, 31)],
}


def scaled_ok(inst: qm.Instance) -> bool:
    w = qm.wq_int(inst, qm.stable(inst, qm.k_hat_hat(inst)))
    return w < LIMIT and inst.scale * inst.N < LIMIT


def accept(inst: qm.Instance) -> bool:
    if not (2 <= inst.N <= inst.S - 1 and 1 <= inst.Bl < inst.N):
        return False
    need = inst.scale * inst.Bl

    def ok(k) -> bool:
        return qm.b_int(inst, qm.stable(inst, k)) >= need

    hh = qm.k_hat_hat(inst)
    next_largest = (hh[0] - 1,) + hh[1:]
    return ok(hh) and not ok(qm.k_hat(inst)) and ok(next_largest)


def draw(S: int, index: int, n_max: int = 38) -> qm.Instance:
    rng = random.Random(f"{S}-{index}")
    while True:
        inst = qm.Instance(
            S=S,
            N=rng.randint(2, min(n_max, S - 1)),
            lam=rng.randint(5, 99),
            mu=rng.randint(1, 49),
            Bl=rng.randint(1, 4),
        )
        if accept(inst) and scaled_ok(inst):
            return inst


def name(S: int, index: int) -> str:
    return f"q-s{S:03d}-{index}"


def dzn(inst: qm.Instance, label: str) -> str:
    return (
        f"% {label}: Terekhov and Beck (2008) generator, see instances/generate.py.\n"
        f"% {qm.n_policies(inst)} policies.\n"
        f"capacity = {inst.S};\nworkers = {inst.N};\narrival_rate = {inst.lam};\n"
        f"service_rate = {inst.mu};\nback_room_min = {inst.Bl};\nscale = {inst.scale};\n"
    )


def instances(set_name: str) -> list[tuple[str, qm.Instance]]:
    return [(name(S, i), draw(S, i)) for S, i in SETS[set_name]]


MANIFEST_FIELDS = ["instance", "S", "N", "lambda", "mu", "Bl", "scale", "policies"]


def manifest(rows: list[tuple[str, qm.Instance]]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(MANIFEST_FIELDS)
    for label, inst in rows:
        w.writerow(
            [label, inst.S, inst.N, inst.lam, inst.mu, inst.Bl, inst.scale, qm.n_policies(inst)]
        )
    return out.getvalue()


def paper_stems() -> list[str]:
    """The paper set's instance names, from the committed manifest."""
    with MANIFEST.open(newline="") as fh:
        return [row["instance"] for row in csv.DictReader(fh)]


def paper_policies() -> dict[str, int]:
    with MANIFEST.open(newline="") as fh:
        return {row["instance"]: int(row["policies"]) for row in csv.DictReader(fh)}


def small_stems() -> list[str]:
    return [name(S, i) for S, i in SETS["small"]]


def write(directory: Path, rows: list[tuple[str, qm.Instance]]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for label, inst in rows:
        (directory / f"{label}.dzn").write_text(dzn(inst, label))


def check() -> list[str]:
    """Differences between a fresh draw and the committed files."""
    problems = []
    for label, inst in instances("small"):
        path = SMALL / f"{label}.dzn"
        if not path.exists() or path.read_text() != dzn(inst, label):
            problems.append(f"{path.relative_to(HERE)} differs from a fresh draw")
    if MANIFEST.read_text() != manifest(instances("paper")):
        problems.append("paper.csv differs from a fresh draw")
    if PAPER.exists():
        for label, inst in instances("paper"):
            path = PAPER / f"{label}.dzn"
            if path.exists() and path.read_text() != dzn(inst, label):
                problems.append(f"{path.relative_to(HERE)} differs from a fresh draw")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("action", nargs="?", choices=["prepare", "small", "manifest"])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.check:
        problems = check()
        for p in problems:
            print(f"FAIL {p}", file=sys.stderr)
        if problems:
            sys.exit(1)
        print("instances match a fresh draw")
    if args.list:
        for set_name in SETS:
            for label, inst in instances(set_name):
                n = qm.n_policies(inst)
                print(
                    f"{set_name:<6} {label}: N={inst.N} lambda={inst.lam} mu={inst.mu} "
                    f"Bl={inst.Bl} policies={n:.3g} log10={math.log10(n):.1f}"
                )
    if args.action == "prepare":
        rows = instances("paper")
        if MANIFEST.read_text() != manifest(rows):
            sys.exit("a fresh draw differs from paper.csv; not writing")
        write(PAPER, rows)
        print(f"wrote {len(rows)} instances to {PAPER}")
    elif args.action == "small":
        write(SMALL, instances("small"))
    elif args.action == "manifest":
        MANIFEST.write_text(manifest(instances("paper")))


if __name__ == "__main__":
    main()
