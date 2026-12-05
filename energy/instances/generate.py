#!/usr/bin/env python3
"""Write the energy experiment's instances, or check the committed ones.

    uv run python energy/instances/generate.py            # write every instance
    uv run python energy/instances/generate.py --check    # compare with the committed files

Free rectangle packing (instances/*.dzn). Each rectangle has a fixed area;
its width and height are free as long as their product is the area. All
rectangles go into a strip of fixed width, and the strip height is
minimised. The strip width is ceil(sqrt(total area)).

* free-N (Yang, Schutt and Stuckey, CPAIOR 2019, "free rectangle packing"):
  areas i * (2N - i) for i = 1..N, largest first.
* rand-nK-sS: K rectangles with area a * b, a and b uniform in 2..6, from
  random.Random(S); the strip is at least 6 wide.
* gap-sS: 5 to 7 rectangles with areas from a set with primes and few
  divisors, in a narrow strip of width 5..8, from random.Random(1000 + S).
  The seeds are those whose optimum is above the area bound; the cross-check
  uses them.

Scheduling with fixed work content (instances/sched/*.dzn), derived from
PSPLIB j30 (benchmarks/psplib-j30/):

* Keep the 30 real jobs and their precedences (the dummy source and sink are
  dropped; PSPLIB numbers jobs topologically).
* Keep one renewable resource k*, the one with the largest load
  sum_j d_j r_jk / R_k. Its capacity is R = R_k*.
* A job j with r_jk* > 0 gets work content W_j = d_j * r_jk* and may run
  with any integer shape d * h = W_j with h in [max(1, ceil(r_jk* / f)),
  min(R, f * r_jk*)], flexibility f = 2. The original mode is always
  allowed. A job with r_jk* = 0 keeps its duration and uses no resource.
* <name>-f2-kK keeps only the first K real jobs, a sub-project; the
  cross-check uses these.

This is the discrete time/resource trade-off problem (De Reyck,
Demeulemeester and Herroelen 1998) with exact work content.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PSPLIB = HERE.parent / "benchmarks" / "psplib-j30"

# The j30 parameter sets with resource factor 1 (every job uses every
# resource), instances 1 to 5 of each.
SCHED_SETS = [13, 14, 15, 16, 29, 30, 31, 32, 45, 46, 47, 48]
SCHED_FLEX = 2
# Sub-projects for the cross-check: (PSPLIB name, jobs kept).
SUB_PROJECTS = [(f"j30{s}_1", k) for k in (8, 10) for s in (13, 14, 29, 45)]


# ---------------------------------------------------------------------------
# Packing
# ---------------------------------------------------------------------------


def packing(name: str, areas: list[int], width: int) -> str:
    return (
        f"% {name}: {len(areas)} rectangles, total area {sum(areas)}\n"
        f"n_rects = {len(areas)};\n"
        f"area = {areas};\n"
        f"strip_width = {width};\n"
    )


def free_family(n: int) -> tuple[str, str]:
    areas = sorted((i * (2 * n - i) for i in range(1, n + 1)), reverse=True)
    name = f"free-{n}"
    return name, packing(name, areas, math.isqrt(sum(areas) - 1) + 1)


def random_family(n: int, seed: int) -> tuple[str, str]:
    rng = random.Random(seed)
    areas = sorted((rng.randint(2, 6) * rng.randint(2, 6) for _ in range(n)), reverse=True)
    name = f"rand-n{n}-s{seed}"
    return name, packing(name, areas, max(6, math.isqrt(sum(areas) - 1) + 1))


def gap_family(seed: int) -> tuple[str, str]:
    rng = random.Random(1000 + seed)
    n = rng.randint(5, 7)
    choices = [5, 7, 9, 10, 12, 14, 15, 16, 18, 21, 25]
    areas = sorted((rng.choice(choices) for _ in range(n)), reverse=True)
    name = f"gap-s{seed}"
    return name, packing(name, areas, rng.randint(5, 8))


def packing_instances() -> dict[Path, str]:
    out = []
    out += [free_family(n) for n in range(4, 19)]
    out += [random_family(n, s) for n in (4, 5, 6, 8, 10, 12, 14) for s in (1, 2)]
    out += [random_family(n, s) for n in (16, 20, 24) for s in (1, 2, 3)]
    out += [gap_family(s) for s in (1, 4, 10, 18, 24, 25, 27, 34)]
    return {HERE / f"{name}.dzn": text for name, text in out}


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------


def parse_sm(path: Path) -> dict:
    lines = path.read_text().splitlines()
    i = next(k for k, line in enumerate(lines) if line.startswith("PRECEDENCE RELATIONS"))
    succ = {}
    k = i + 2
    while not lines[k].startswith("*"):
        f = lines[k].split()
        succ[int(f[0])] = [int(v) for v in f[3:]]
        k += 1
    i = next(k for k, line in enumerate(lines) if line.startswith("REQUESTS/DURATIONS"))
    k = i + 3
    dur, req = {}, {}
    while not lines[k].startswith("*"):
        f = lines[k].split()
        dur[int(f[0])] = int(f[2])
        req[int(f[0])] = [int(v) for v in f[3:]]
        k += 1
    i = next(k for k, line in enumerate(lines) if line.startswith("RESOURCEAVAILABILITIES"))
    caps = [int(v) for v in lines[i + 2].split()]
    return {"succ": succ, "dur": dur, "req": req, "caps": caps}


def transform(sm: dict, f: int, keep: int = 0) -> dict:
    jobs = sorted(sm["dur"])
    real = jobs[1:-1]
    if keep > 0:
        real = real[:keep]  # jobs are numbered topologically, so this is a sub-project
    caps = sm["caps"]
    load = [sum(sm["dur"][j] * sm["req"][j][r] for j in real) / caps[r] for r in range(len(caps))]
    kstar = max(range(len(caps)), key=lambda r: (load[r], -r))
    cap = caps[kstar]
    idx = {j: n + 1 for n, j in enumerate(real)}
    work, fixed, hmin, hmax, succ = [], [], [], [], []
    for j in real:
        d, r = sm["dur"][j], sm["req"][j][kstar]
        if r > 0 and d > 0:
            work.append(d * r)
            fixed.append(0)
            lo, hi = (1, cap) if f == 0 else (max(1, math.ceil(r / f)), min(cap, f * r))
            hmin.append(lo)
            hmax.append(hi)
        else:
            work.append(0)
            fixed.append(d)
            hmin.append(0)
            hmax.append(0)
        succ.append(sorted(idx[s] for s in sm["succ"][j] if s in idx))
    return {
        "resource": kstar + 1,
        "capacity": cap,
        "work": work,
        "fixed": fixed,
        "hmin": hmin,
        "hmax": hmax,
        "succ": succ,
    }


def scheduling(name: str, inst: dict, f: int) -> str:
    n = len(inst["work"])
    succ = ", ".join("{" + ", ".join(map(str, s)) + "}" for s in inst["succ"])
    return (
        f"% {name}: PSPLIB {name.split('-')[0]}, resource {inst['resource']}, flexibility f = {f}\n"
        f"n_tasks = {n};\n"
        f"capacity = {inst['capacity']};\n"
        f"work = {inst['work']};\n"
        f"fixed_duration = {inst['fixed']};\n"
        f"min_height = {inst['hmin']};\n"
        f"max_height = {inst['hmax']};\n"
        f"successors = [{succ}];\n"
    )


def scheduling_instances() -> dict[Path, str]:
    out = {}
    f = SCHED_FLEX
    for s in SCHED_SETS:
        for k in range(1, 6):
            stem = f"j30{s}_{k}"
            name = f"{stem}-f{f}"
            text = scheduling(name, transform(parse_sm(PSPLIB / f"{stem}.sm"), f), f)
            out[HERE / "sched" / f"{name}.dzn"] = text
    for stem, keep in SUB_PROJECTS:
        name = f"{stem}-f{f}-k{keep}"
        text = scheduling(name, transform(parse_sm(PSPLIB / f"{stem}.sm"), f, keep), f)
        out[HERE / "sched" / f"{name}.dzn"] = text
    return out


def instances() -> dict[Path, str]:
    return packing_instances() | scheduling_instances()


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--check", action="store_true", help="compare with the committed files")
    args = p.parse_args()
    files = instances()
    if not args.check:
        for path, text in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        print(f"wrote {len(files)} instances")
        return
    committed = set(HERE.glob("*.dzn")) | set((HERE / "sched").glob("*.dzn"))
    differ = sorted(p for p, text in files.items() if not p.exists() or p.read_text() != text)
    extra = sorted(committed - set(files))
    for path in differ:
        print(f"FAIL {path.relative_to(HERE)}: differs from the generator's output")
    for path in extra:
        print(f"FAIL {path.relative_to(HERE)}: not written by the generator")
    if differ or extra:
        sys.exit(1)
    print(f"{len(files)} instances match the generator")


if __name__ == "__main__":
    main()
