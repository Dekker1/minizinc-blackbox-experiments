#!/usr/bin/env python3
"""Build the instances from the raw benchmark files and the sine generator.

    uv run python transitions/make_instances.py            # suite and test sets
    uv run python transitions/make_instances.py --set test
    uv run python transitions/make_instances.py --check    # rebuild, compare with the manifest
    uv run python transitions/make_instances.py --write-manifest

The selection is instances/selection.json. Each instance gets, under
instances/generated/<family>/ (suite) or instances/generated/test/ (test):

    <name>.json        the instance with its exact transition data (the validator reads it)
    <name>.dzn         windows, arc mask and minimum transitions, shared by every model
    <name>-pwl.dzn     the arrival functions as integer segments (td-pwl, td-bb-pwl)
    <name>-table.dzn   the arrival functions tabulated (td-table)
    <name>-sine.dzn    the sine coefficients (td-bb-sine; sine family only)
    <name>.stats.json  segment and table sizes

The generated files are not in git (the ari15 tables at S = 100 alone take
200 MB). instances/MANIFEST.sha256 holds their SHA-256 sums, so a machine
that rebuilds them can check it got the same instances; the sine family is
evaluated in floating point, and a different libm could round a value the
other way.

Families:

    ari18r  Arigliano et al. 2018b, 73 speed zones, speeds rounded to 0.01
    ari18x  the same with exact speeds (test set only: checks the rounding)
    ari15   Arigliano et al. 2015, 3 speed zones, exact
    sine    the synthetic family of the prototype, two sine terms per arc

The IGP families are converted from the Lera-Romero JSON format: time is
scaled by an integer factor S, distances and zone boundaries are multiplied by
S and kept as exact rationals, and the integer arrival function is
ceil(S arr(t / S)), which is FIFO. Windows are rounded inwards. Customers are
renumbered by release; meta.order maps them back. See SOURCES.md.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import random
import sys
from fractions import Fraction
from pathlib import Path

from transitions import tdlib

HERE = Path(__file__).resolve().parent
INSTANCES = HERE / "instances"
RAW = INSTANCES / "raw"
GENERATED = INSTANCES / "generated"
MANIFEST = INSTANCES / "MANIFEST.sha256"
SELECTION = INSTANCES / "selection.json"

# Arigliano 2018b speeds have denominators up to 250,000; exact segment
# coefficients would overflow 32 bits, which MiniZinc's Chuffed and the
# blackbox interface need. Rounded to multiples of 1/100.
ARI18_SPEED_GRID = 100

SINE_SLACK = 10.0
SINE_MAX_SLOPE = 0.9


def selection() -> dict:
    return json.loads(SELECTION.read_text())


# ---------------------------------------------------------------------------
# IGP instances in the Lera-Romero JSON format
# ---------------------------------------------------------------------------


def _frac(x) -> Fraction:
    return Fraction(str(x))


def _round_speed(v: Fraction, grid: int) -> Fraction:
    return Fraction(max(1, round(v * grid)), grid)


def convert(raw: Path, scale: int, prefix: str, speed_grid: int = 0) -> tdlib.Instance:
    """One raw JSON instance at time scale `scale`, as an integer instance."""
    d = json.loads(raw.read_text())
    v_count = len(d["distances"])
    s0, s1 = d["start_depot"], d["end_depot"]
    if (s0, s1) != (0, v_count - 1):
        raise ValueError(f"{raw}: expected start depot 0 and end depot n + 1")
    n = v_count - 2
    tw = d["time_windows"]
    if any(_frac(a) > _frac(b) for a, b in tw):
        raise ValueError(f"{raw}: empty time window")
    order = sorted(range(1, n + 1), key=lambda v: (_frac(tw[v][0]), _frac(tw[v][1]), v))

    def orig(k: int, outgoing: bool) -> int:
        if k < n:
            return order[k]
        return s0 if outgoing else s1

    z = [_frac(a) * scale for a, _ in d["speed_zones"]]
    if z[0] != 0:
        raise ValueError(f"{raw}: the first speed zone must start at 0")
    speed, dist, arcs = [], [], []
    for i in range(n + 1):
        rs, rd, ra = [], [], []
        for j in range(n + 1):
            oi, oj = orig(i, True), orig(j, False)
            ok = i != j and d["digraph"]["arcs"][oi][oj] == 1
            ra.append(1 if ok else 0)
            if ok:
                sp = [_frac(v) for v in d["cluster_speeds"][d["clusters"][oi][oj]]]
                if speed_grid:
                    sp = [_round_speed(v, speed_grid) for v in sp]
                rs.append([str(v) for v in sp])
                rd.append(str(_frac(d["distances"][oi][oj]) * scale))
            else:
                rs.append(["1"] * len(z))
                rd.append("0")
        speed.append(rs)
        dist.append(rd)
        arcs.append(ra)
    rounding = f", speeds rounded to 1/{speed_grid}" if speed_grid else ""
    return tdlib.Instance(
        name=f"{prefix}-{d['instance_name']}-S{scale}",
        family="igp",
        n=n,
        release=[math.ceil(_frac(tw[v][0]) * scale) for v in order],
        latest_start=[math.floor(_frac(tw[v][1]) * scale) for v in order],
        duration=[0] * n,
        depot_ready=math.ceil(_frac(tw[s0][0]) * scale),
        depot_due=math.floor(_frac(tw[s1][1]) * scale),
        source=f"{raw.name} ({d.get('dataset_name', '')}), time scale {scale}{rounding}",
        scale=scale,
        z=[str(x) for x in z],
        speed=speed,
        dist=dist,
        arcs=arcs,
        meta={
            "order": order,
            "original": d["instance_name"],
            "dataset": d.get("dataset_name"),
            "speed_grid": speed_grid,
        },
    )


# ---------------------------------------------------------------------------
# Synthetic sine family
# ---------------------------------------------------------------------------


def generate_sine(n: int, horizon: int, seed: int, slack: float = SINE_SLACK) -> tdlib.Instance:
    """The prototype's sine family, in the depot form of tdlib.

    Same random stream as the prototype (showcase 01), so the same (n,
    horizon, seed, slack) gives the same tasks and coefficients. The depot arcs
    have zero transition time, the depot opens at 0 and closes at the latest
    deadline, so the return time is the prototype's makespan. Durations,
    coefficients and windows are drawn in units of horizon / (3 n): the horizon
    only rescales time, which makes it the axis for table size.
    """
    rng = random.Random(seed * 1_000_003 + n * 1009)
    u = horizon / (3 * n)
    duration = [max(1, round(rng.uniform(0.5, 1.5) * u)) for _ in range(n)]
    zero = [0, 0, 1, 0, 0, 1, 0]
    coeff = [[list(zero) for _ in range(n)] for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            base = round(rng.uniform(0.2, 0.6) * u)
            amp1 = rng.uniform(0.3, 1.0) * u
            amp2 = rng.uniform(0.0, 0.4) * u
            period1 = max(4, round(rng.uniform(1 / 6, 1 / 3) * horizon))
            period2 = max(4, round(rng.uniform(1 / 20, 1 / 10) * horizon))
            # The slope of the transition time stays below 1, so the arrival
            # time is increasing (FIFO).
            slope = amp1 * math.pi / period1 + amp2 * math.pi / period2
            if slope > SINE_MAX_SLOPE:
                amp1 *= SINE_MAX_SLOPE / slope
                amp2 *= SINE_MAX_SLOPE / slope
            amp1, amp2 = math.floor(amp1), math.floor(amp2)
            shift1 = int(rng.random() * period1)
            shift2 = int(rng.random() * period2)
            coeff[i][j] = [base, amp1, period1, shift1, amp2, period2, shift2]
    # Windows around a random reference schedule, so every instance is feasible.
    order = list(range(n))
    rng.shuffle(order)
    ref_start = [0] * n
    t, prev = 0, None
    for k in order:
        s = 0 if prev is None else t + tdlib.sine_transition(coeff[prev][k], t)
        ref_start[k] = s
        t = s + duration[k]
        prev = k
    width = round(slack * u)
    release = [max(0, ref_start[k] - round(rng.random() * width)) for k in range(n)]
    deadline = [ref_start[k] + duration[k] + round(rng.random() * width) for k in range(n)]
    perm = sorted(range(n), key=lambda k: (release[k], deadline[k], k))
    full = [
        [
            coeff[perm[a]][perm[b]] if a < n and b < n and a != b else list(zero)
            for b in range(n + 1)
        ]
        for a in range(n + 1)
    ]
    inst = tdlib.Instance(
        name=f"sine-n{n}-T{horizon}-s{seed}",
        family="sine",
        n=n,
        release=[release[k] for k in perm],
        latest_start=[deadline[k] - duration[k] for k in perm],
        duration=[duration[k] for k in perm],
        depot_ready=0,
        depot_due=max(deadline),
        source=f"make_instances.py sine n={n} horizon={horizon} seed={seed} slack={slack}",
        scale=horizon,
        coeff=full,
        meta={"reference_makespan": t, "horizon": horizon, "slack": slack},
    )
    for i in range(n + 1):
        lo, hi = inst.depart_window(i)
        for j in range(n + 1):
            if i != j:
                a = [inst.arrival(i, j, x) for x in range(lo, hi + 1)]
                if any(x > y for x, y in itertools.pairwise(a)):
                    raise AssertionError(f"{inst.name}: arc {i}->{j} is not FIFO")
    return inst


# ---------------------------------------------------------------------------
# Building a set
# ---------------------------------------------------------------------------


def instances(chosen: dict) -> list[tuple[str, tdlib.Instance]]:
    """(family, instance) for every entry of a selection block, in order."""
    out = []
    for name, scales in chosen.get("ari18r", []):
        for s in scales:
            raw = RAW / "ari18" / f"{name}.json"
            out.append(("ari18r", convert(raw, s, "ari18r", ARI18_SPEED_GRID)))
    for name, scales in chosen.get("ari18x", []):
        for s in scales:
            out.append(("ari18x", convert(RAW / "ari18" / f"{name}.json", s, "ari18x")))
    for name, scales in chosen.get("ari15", []):
        for s in scales:
            out.append(("ari15", convert(RAW / "ari15" / f"{name}.json", s, "ari15")))
    for n, horizon, seed in chosen.get("sine", []):
        out.append(("sine", generate_sine(n, horizon, seed)))
    return out


def build(which: str, out: Path = GENERATED, quiet: bool = False) -> list[Path]:
    """Write the suite or the test set under `out`; returns the files written."""
    sel = selection()
    chosen = sel["test"] if which == "test" else sel
    written = []
    for family, inst in instances(chosen):
        target = out / ("test" if which == "test" else family)
        stats = tdlib.write_all(inst, target)
        suffixes = [".json", ".dzn", "-pwl.dzn", "-table.dzn", ".stats.json"]
        if inst.family == "sine":
            suffixes.append("-sine.dzn")
        written.extend(target / f"{inst.name}{s}" for s in suffixes)
        if not quiet:
            print(f"{inst.name}: {json.dumps(stats)}", flush=True)
    return written


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_manifest() -> dict[str, str]:
    entries = {}
    for line in MANIFEST.read_text().splitlines():
        if line.strip():
            digest, rel = line.split(maxsplit=1)
            entries[rel] = digest
    return entries


def check(files: list[Path], root: Path = GENERATED) -> list[str]:
    """Differences between `files` (under `root`) and the manifest's entries for them."""
    manifest = read_manifest()
    problems = []
    for f in files:
        rel = f.relative_to(root).as_posix()
        if rel not in manifest:
            problems.append(f"{rel}: not in the manifest")
        elif sha256(f) != manifest[rel]:
            problems.append(f"{rel}: differs from the manifest")
    return problems


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--set", choices=["suite", "test", "all"], default="all")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="compare with the manifest")
    group.add_argument("--write-manifest", action="store_true")
    args = p.parse_args()

    sets = ["suite", "test"] if args.set == "all" else [args.set]
    files = [f for s in sets for f in build(s)]
    files = [f for f in files if not f.name.endswith(".stats.json")]
    if args.write_manifest:
        if args.set != "all":
            sys.exit("--write-manifest needs every set (--set all)")
        lines = [f"{sha256(f)}  {f.relative_to(GENERATED).as_posix()}" for f in sorted(files)]
        MANIFEST.write_text("\n".join(lines) + "\n")
        print(f"{len(lines)} files in {MANIFEST}")
    elif args.check:
        problems = check(files)
        for problem in problems:
            print(f"MISMATCH {problem}", file=sys.stderr)
        if problems:
            sys.exit(1)
        print(f"{len(files)} files match {MANIFEST.name}")


if __name__ == "__main__":
    main()
