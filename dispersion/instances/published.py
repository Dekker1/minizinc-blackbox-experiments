#!/usr/bin/env python3
"""Import the published pDD benchmarks of Iosif, Ploskas, Stergiou and Tsouros.

Source: https://github.com/pkiosif/Modeling-pDDs (MIT licence), pinned to
commit COMMIT below. These are the instances of "Modeling the p-dispersion
problem with distance constraints" (ModRef 2025, CP 2026): MDPLIB-based
classes (GKD d1, MDG-a1, MDG-b15, MDG-b40), grid classes, and the BINS case
study, with 100 to 2000 sites and 5 to 150 facilities, ten instances each.

File format: "n p", then n(n - 1)/2 rows "i j distance" in upper-triangle
order, then p(p - 1)/2 rows "a b r" with 0-based positions, meaning
distance > r. Distances and requirements are reals in the MDPLIB and BINS
classes. The grid files number sites by grid node; the authors' readers
ignore the site columns and use the row order, and so does this importer.

Conversion follows the authors' readers exactly: with k decimals, a value x
becomes int(float(x) * 10**k), truncated toward zero (OR-Tools/CP Optimizer
readers: k = 0; Choco reader: `decimalPoints` = k, Java double arithmetic, the
same as Python's). k = 0 is what the published experiments used ("we have
decided to only retain the integer part of these distances", CP 2026, 3.4).
A strict requirement r is stored inclusive as r + 1, as in generate.py.

Output per instance, as generate.py writes it: <stem>.dzn, .bb.dzn, .dist and
.json in published/k<decimals>/, with stem <class>-i<k>-k<decimals>; the
instance number k is the authors' file number (0..9 for GRID and BINS,
new1..new10 for MDPLIB). None of it is in git: the instances bench.py uses
take about 550 MB.

Usage:
    uv run python dispersion/instances/published.py prepare     # what bench.py uses
    uv run python dispersion/instances/published.py list
    uv run python dispersion/instances/published.py fetch [--class C ...] [--count N]
    uv run python dispersion/instances/published.py convert [--class C ...] [--count N] [--decimals K]
    uv run python dispersion/instances/published.py stats [--class C ...] [--count N]
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate import write, write_bb

HERE = Path(__file__).resolve().parent
RAW = HERE / "published" / "raw"
COMMIT = "1b1cd7af15d86677c608d20b8ae4d24dc62f3bc9"
BASE = f"https://raw.githubusercontent.com/pkiosif/Modeling-pDDs/{COMMIT}/Benchmarks"


# short class name -> (directory, file name for instance number k, k range, label in the papers)
def _mdplib(stem):
    return lambda k: f"{stem}_new{k}.txt"


def _numbered(k):
    return f"{k}.txt"


CLASSES = {
    # MDPLIB-based (ModRef 2025, CP 2026)
    "gkd-d1-n100-p10": (
        "MDPLIB/GKD_d_1_n100_coor_m10_p2",
        _mdplib("GKD_d_1_n100_coor"),
        range(1, 11),
        "d1 (100,10)",
    ),
    "gkd-d1-n500-p50": (
        "MDPLIB/GKD_d_1_n500_coor_m50_div8",
        _mdplib("GKD_d_1_n500_coor_m50_div8"),
        range(1, 11),
        "d1 (500,50)",
    ),
    "gkd-d1-n1000-p100": (
        "MDPLIB/GKD_d_1_n1000_coor_m100_div8",
        _mdplib("GKD_d_1_n1000_coor_m100_div8"),
        range(1, 11),
        "d1 (1000,100)",
    ),
    "mdga-a1-n100-p10": (
        "MDPLIB/MDG-a_1_100_m10_p2",
        _mdplib("MDG-a_1_100_m10"),
        range(1, 11),
        "a1 (100,10)",
    ),
    "mdgb-b15-n500-p50": (
        "MDPLIB/MDG-b_15_n500_m50_div8",
        _mdplib("MDG-b_15_n500_m50"),
        range(1, 11),
        "b15 (500,50)",
    ),
    "mdgb-b40-n2000-p100": (
        "MDPLIB/MDG-b_40_n2000_m100_div8",
        _mdplib("MDG-b_40_n2000_m100"),
        range(1, 11),
        "b40 (2K,100)",
    ),
    # grid: <side>_<sites>_<p>_div8 (requirements in [0, max/8]); the 10-* classes are CP 2023's
    "grid-10-n30-p5": ("GRID/10-30-05", _numbered, range(10), "(5,30)"),
    "grid-10-n30-p10": ("GRID/10-30-10", _numbered, range(10), "(10,30)"),
    "grid-10-n80-p5": ("GRID/10-80-5", _numbered, range(10), "(5,80)"),
    "grid-10-n80-p10": ("GRID/10-80-10", _numbered, range(10), "(10,80)"),
    "grid-20-n150-p50": ("GRID/20_150_50_div8", _numbered, range(10), "(20,150,50)"),
    "grid-20-n300-p100": ("GRID/20_300_100_div8", _numbered, range(10), "(20,300,100)"),
    "grid-40-n400-p100": ("GRID/40_400_100_div8", _numbered, range(10), "g7 (400,100)"),
    "grid-55-n500-p70": ("GRID/55_500_70_div8", _numbered, range(10), "(55,500,70)"),
    "grid-50-n700-p100": ("GRID/50_700_100_div8", _numbered, range(10), "g9 (700,100)"),
    "grid-60-n1000-p100": ("GRID/60_1000_100_div8", _numbered, range(10), "g1 (60,1K,100)"),
    "grid-60-n1000-p150": ("GRID/60_1000_150_div8", _numbered, range(10), "g10 (1000,150)"),
    # BINS case study (CP 2026): sites drawn from about 4000 bin locations in Kozani
    "bins-n500-p50": ("BINS/bins_500_50_div8", _numbered, range(10), "(500,50)"),
    "bins-n500-p70": ("BINS/bins_500_70_div8", _numbered, range(10), "bin2 (500,70)"),
    "bins-n1000-p50": ("BINS/bins_1000_50_div8", _numbered, range(10), "(1000,50)"),
    "bins-n2000-p100": ("BINS/bins_2000_100_div8", _numbered, range(10), "bin4 (2000,100)"),
}


# The instances bench.py runs: the first two of each class. The distance
# precision k matters only to the tuple model, whose pair-distance domains get
# holes as k grows, so k = 1 and 2 are added on the classes with real-valued
# distances, at both sizes.
PER_CLASS = 2
K_SWEEP = (
    "bins-n500-p50",
    "bins-n2000-p100",
    "mdgb-b15-n500-p50",
    "mdgb-b40-n2000-p100",
    "gkd-d1-n500-p50",
)
K0_ONLY = (
    "grid-20-n150-p50",
    "grid-20-n300-p100",
    "grid-40-n400-p100",
    "grid-55-n500-p70",
    "grid-50-n700-p100",
    "grid-60-n1000-p100",
    "grid-60-n1000-p150",
    "bins-n500-p70",
    "bins-n1000-p50",
    "gkd-d1-n1000-p100",
)


def benchmark() -> list[tuple[str, int]]:
    """(class, decimals) of every class bench.py runs, PER_CLASS instances each."""
    return [(c, k) for k in (0, 1, 2) for c in K_SWEEP] + [(c, 0) for c in K0_ONLY]


def stems() -> list[str]:
    """The stems of the instances bench.py runs."""
    out = []
    for cls, k in benchmark():
        ks = list(CLASSES[cls][2])[:PER_CLASS]
        out += [f"{cls}-i{i}-k{k}" for i in ks]
    return out


def directory(stem: str) -> Path:
    """The directory of a converted instance, from its stem."""
    return HERE / "published" / stem.rsplit("-", 1)[1]


def selected(a) -> list[tuple[str, int, Path]]:
    out = []
    for cls in a.cls or CLASSES:
        if cls not in CLASSES:
            raise SystemExit(f"unknown class {cls}; see `list`")
        d, name, ks, _ = CLASSES[cls]
        for k in list(ks)[: a.count]:
            out.append((cls, k, RAW / d / name(k)))
    return out


def fetch(a) -> None:
    for cls, k, path in selected(a):
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"{BASE}/{path.relative_to(RAW).as_posix()}"
        tmp = path.with_suffix(".part")
        with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        tmp.rename(path)
        print(f"{cls} i{k}: {path.stat().st_size // 1000} KB", flush=True)


def read(path: Path, decimals: int) -> tuple[list[list[int]], list[list[int]]]:
    """Distance matrix and inclusive requirement matrix, converted as the authors' readers do."""
    scale = 10.0**decimals  # Math.pow(10, dPoints)
    with open(path) as f:
        lines = [ln for ln in (l.strip() for l in f) if ln]
    n, p = map(int, lines[0].split())
    if len(lines) != 1 + n * (n - 1) // 2 + p * (p - 1) // 2:
        raise SystemExit(
            f"{path}: {len(lines)} lines, expected 1 + {n * (n - 1) // 2} + {p * (p - 1) // 2}"
        )
    d = [[0] * n for _ in range(n)]
    it = iter(lines[1:])
    for i in range(n - 1):
        row = d[i]
        for j in range(i + 1, n):
            v = int(float(next(it).split()[2]) * scale)
            if v < 0:
                raise SystemExit(f"{path}: negative distance")
            row[j] = d[j][i] = v
    r = [[0] * p for _ in range(p)]
    seen = set()
    for ln in it:
        a_, b_, x = ln.split()
        a_, b_ = int(a_), int(b_)
        if not (0 <= a_ < b_ < p) or (a_, b_) in seen:
            raise SystemExit(f"{path}: bad requirement row {ln!r}")
        seen.add((a_, b_))
        r[a_][b_] = r[b_][a_] = int(float(x) * scale) + 1  # distance > r  <=>  distance >= r + 1
    return d, r


def convert(a) -> None:
    out = Path(a.out) if a.out else HERE / "published" / f"k{a.decimals}"
    for cls, k, path in selected(a):
        if not path.exists():
            raise SystemExit(f"{path} missing; run fetch first")
        stem = f"{cls}-i{k}-k{a.decimals}"
        if (out / f"{stem}.json").exists():
            write_bb(out, stem)  # the checkout may have moved
            continue
        d, r = read(path, a.decimals)
        if max(map(max, d)) >= 2**31:
            raise SystemExit(f"{stem}: distances exceed int32")
        write(out, stem, f"{cls}-k{a.decimals}", k, d, r)
        print(stem, flush=True)


def stats(a) -> None:
    print(
        f"{'instance':28s} {'n':>5s} {'p':>4s} {'pairs':>8s}  distinct values (max) at k = 0, 1, 2"
    )
    for cls, k, path in selected(a):
        if not path.exists():
            continue
        cells = []
        for dec in (0, 1, 2):
            d, _ = read(path, dec)
            vals = {v for i, row in enumerate(d) for v in row[i + 1 :]}
            cells.append(f"{len(vals):8d} ({max(vals)})")
        n = len(d)
        print(
            f"{cls + '-i' + str(k):28s} {n:5d} {len(_):4d} {n * (n - 1) // 2:8d}  "
            + "  ".join(cells),
            flush=True,
        )


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("prepare")
    for name in ("fetch", "convert", "stats"):
        s = sub.add_parser(name)
        s.add_argument("--class", dest="cls", action="append")
        s.add_argument("--count", type=int, default=10)
        if name == "convert":
            s.add_argument("--decimals", type=int, default=0)
            s.add_argument("--out")
    a = ap.parse_args()
    if a.cmd == "prepare":
        for decimals in (0, 1, 2):
            classes = sorted({c for c, k in benchmark() if k == decimals})
            args = argparse.Namespace(cls=classes, count=PER_CLASS, decimals=decimals, out=None)
            fetch(args)
            convert(args)
    elif a.cmd == "list":
        for cls, (d, _, ks, label) in CLASSES.items():
            print(f"{cls:22s} {label:18s} {len(ks)} instances  Benchmarks/{d}")
    else:
        {"fetch": fetch, "convert": convert, "stats": stats}[a.cmd](a)


if __name__ == "__main__":
    main()
