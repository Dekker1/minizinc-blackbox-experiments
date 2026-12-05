#!/usr/bin/env python3
"""Download J. E. Beasley's OR-Library instances and convert them to MiniZinc data.

Source: OR-Library, https://people.brunel.ac.uk/~mastjjb/jeb/orlib/ (data in
files/), under the MIT licence of legal.html ("Copyright (c) (2010) (J E
Beasley)"). SOURCES.md lists every file with its origin. Each download is
checked against the SHA-256 in SHA256 below, so every machine converts the
same bytes.

Sets (prefix of the instance names):

- mknap1 (7 problems, Petersen 1967) and mknap2 (48 problems from the
  literature: sento, weing, weish, pb, hp): multidimensional knapsack with
  the optima given in the files;
- cb1 to cb9, from mknapcb1 to mknapcb9 (Chu and Beasley 1998): 30 problems
  each, 5, 10 or 30 constraints by 100, 250 or 500 items (cb1 5x100, cb2
  5x250, cb3 5x500, cb4 10x100, ..., cb9 30x500), with the best values of
  Chu and Beasley's genetic algorithm (mkcbres.txt) and the proved optima
  in optima.py;
- gap1 to gap12 (Osman 1995; Cattrysse, Salomon and Van Wassenhove 1994):
  generalised assignment with 5 to 10 agents and 15 to 60 jobs, as
  maximisation, with the optima of gapinfo.html;
- gapa to gapd (Chu and Beasley 1997): generalised assignment with 5 to 20
  agents and 100 or 200 jobs, as minimisation, with the values in optima.py.

Each .dzn also carries the duals of the root LP, for the root cut of the
plain models (models/mkp.mzn, models/gap.mzn). They are integers Y with the
sign each row allows, scaled by a power of two S, for the problem as a
maximisation (the costs of a minimisation negated). For any such Y, weak
duality makes the cut valid; the duals only decide its strength. HiGHS
need not return the same duals on every platform, so they are kept in
root_duals.csv (in git) and `prepare` uses those. `duals` recomputes them
with the pinned HiGHS (lpsolve.py), checks each cut and rewrites the file.

Output: published/raw/ (downloads), published/mkp/<name>.dzn and
published/gap/<name>.dzn, none of it in git. small/ holds the few instances
the tests and crosscheck.py use, converted the same way and committed.

Usage:
    uv run python lp-relaxation/instances/published.py prepare [--from DIR]
    uv run python lp-relaxation/instances/published.py duals
    uv run python lp-relaxation/instances/published.py small [--check]
    uv run python lp-relaxation/instances/published.py list
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import re
import shutil
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import optima

PUBLISHED = HERE / "published"
RAW = PUBLISHED / "raw"
SMALL = HERE / "small"
DUALS = HERE / "root_duals.csv"
BASE = "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files"
LIMIT = 2**30  # every root-cut coefficient below this, for Chuffed's 32-bit integers

SHA256 = {
    "gap1.txt": "3395ba9f775d5a608ad107e946021a89688bc0d62b5a5c07585744ea98b1d706",
    "gap2.txt": "84ea4769a7a03e87746be10951fe64b32572c90be4c1c531ae92d437c2c8577b",
    "gap3.txt": "1f3e510ed64f51d66ae937da92c47f129296de910134832ec68e3d088c0ca1b2",
    "gap4.txt": "5dd459ffba5bd9230ca4564eed60a15e969b40425980fcd86d1179fe57a6c0a4",
    "gap5.txt": "ee5348cba2f894370273a16a8c157795f0e480f1f65fb645e36b6d1cb9e16eb5",
    "gap6.txt": "ee8a4a3cec50bde1b8544ba8d2908b0e00266b32630fa0ed2a04ef363656a784",
    "gap7.txt": "d2014b2f271bf06852e6f52f1063a93e16952ffd707e21383af1e77555d6c059",
    "gap8.txt": "6accdf67435fd37dbe9443412a3adaa7cf23845791868f98e1c36725ca05e3cd",
    "gap9.txt": "7f5f062592237ed267ba156d5f92c65b3913ade6b7e090b6ed9d98c606428294",
    "gap10.txt": "cf61d6b2c94ae2e6c74ba2b6afb787672b03c52980d08755ce2aca513de0fcf5",
    "gap11.txt": "baa3d922c87daa41f57bbfb6d2f550cc052e19cacb248911d25719e470dd10fc",
    "gap12.txt": "1d2194a19ba44a57ac13df745c181e4f7a7e665a426a9602336262803665fa8f",
    "gapa.txt": "cc6b50abf72f2862bb8b3fdc928372102f12b3ab4a15da2ec9a0beabba2dad30",
    "gapb.txt": "67f8374979cef7767109108a48fb0a60d310d15cde0fbdae38d543be17255f60",
    "gapc.txt": "a031252f57febef30067deeaf48a44ab3ab93ccc6e10bf95a775a8646025a0eb",
    "gapd.txt": "4e9e843ff7766d65a0d0b370b2ca79d2b468709ba1e39f470553c3d13873d52b",
    "mkcbres.txt": "b7965362550910ce93220f0522a0f5dbd7e6e3ea30640576ba1359a4ddfe9607",
    "mknap1.txt": "727c5f90b6acafa0896ce4b5b5559e2995303b735ee083a07e9b724738fac283",
    "mknap2.txt": "5acd4c5eee04273f56800f95cac7ea847a95b252db3df345826ee598e646faeb",
    "mknapcb1.txt": "53011406c49617c8fe0bd783cf4bd3f0552657a70d56529c926304f750d995c3",
    "mknapcb2.txt": "3a90938318e989d8706c5415df3716ea547806761a58bf282f899cfecf08ad90",
    "mknapcb3.txt": "163821f9990e1e408b7a550dad0f22f4be9195843123227b5f82b2d71e29a0fd",
    "mknapcb4.txt": "291183198f7842f52a40979283fac2f42e5cccbca500dada05d51fa36797a039",
    "mknapcb5.txt": "2b415ee9234415c2fe79af0cd0c445bed143e48982a995a6a1c020bb17810dbf",
    "mknapcb6.txt": "ba56d75ecae68e94581b477bd36b925034c04ee6e4b03876a816de9031a3e321",
    "mknapcb7.txt": "22442d9a0d32874c4fabb886ab8586e5b85bdf9d0a4d6624720d069b1591427d",
    "mknapcb8.txt": "2cd2e805dc7e7e3a2aff41e9bf3e527ca68682c6d877bddc6618efae82d944d2",
    "mknapcb9.txt": "c834aef31173394b6d4b5651b0a1a2d0f0a597c27411203b367c51f26f11fe4a",
}

# Chu and Beasley's files by their mkcbres.txt label: constraints.items.
CB_SIZES = {
    1: "5.100", 2: "5.250", 3: "5.500", 4: "10.100", 5: "10.250", 6: "10.500",
    7: "30.100", 8: "30.250", 9: "30.500",
}  # fmt: skip

# OR-Library gapinfo.html: optima of gap1 to gap12 as maximisation problems.
GAP_OPTIMA = {
    1: [336, 327, 339, 341, 326], 2: [434, 436, 420, 419, 428], 3: [580, 564, 573, 570, 564],
    4: [656, 644, 673, 647, 664], 5: [563, 558, 564, 568, 559], 6: [761, 759, 758, 752, 747],
    7: [942, 949, 968, 945, 951], 8: [1133, 1134, 1141, 1117, 1127],
    9: [709, 717, 712, 723, 706], 10: [958, 963, 960, 947, 947],
    11: [1139, 1178, 1195, 1171, 1171], 12: [1451, 1449, 1433, 1447, 1446],
}  # fmt: skip

# The instances in small/: those the tests and the cross-check run.
SMALL_NAMES = [
    "mknap1-01", "mknap1-02", "mknap1-03", "mknap1-04", "mknap1-05", "weing1", "pb5",
    "gap1-1", "gap1-3", "gap1-5", "gap5-2",
]  # fmt: skip


# ---------------------------------------------------------------------------
# Download


def fetch(source: Path | None = None) -> None:
    """Every file in SHA256 into published/raw, from OR-Library or a local copy."""
    RAW.mkdir(parents=True, exist_ok=True)
    for name, digest in SHA256.items():
        path = RAW / name
        if not path.exists() or sha256(path) != digest:
            tmp = path.with_suffix(".part")
            if source is not None:
                shutil.copyfile(source / name, tmp)
            else:
                with urllib.request.urlopen(f"{BASE}/{name}", timeout=120) as r:
                    tmp.write_bytes(r.read())
            if sha256(tmp) != digest:
                tmp.unlink()
                raise SystemExit(f"{name}: SHA-256 does not match; the file has changed")
            tmp.rename(path)
            print(f"fetched {name}", flush=True)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Parsers


def numbers(text: str) -> list[float]:
    return [float(t) for t in re.findall(r"-?\d+(?:\.\d+)?", text)]


def ints(values: list[float]) -> list[int]:
    out = []
    for v in values:
        if v != int(v):
            raise ValueError(f"non-integer value {v}")
        out.append(int(v))
    return out


def parse_mknap_std(path: Path, prefix: str) -> list[dict]:
    """mknap1 and mknapcb format: K, then per problem n m opt, p, r (m x n), b."""
    vals = numbers(path.read_text())
    pos = 0

    def take(k: int) -> list[float]:
        nonlocal pos
        chunk = vals[pos : pos + k]
        pos += k
        return chunk

    (count,) = ints(take(1))
    problems = []
    for k in range(count):
        n, m = ints(take(2))
        (opt,) = take(1)
        raw_profit = take(n)
        # mknap1 problem 2 has profits with one decimal: scale them (and the
        # optimum) by 10 so the data stay integral. The weights are integral.
        scale = 1
        while any(abs(v * scale - round(v * scale)) > 1e-9 for v in [*raw_profit, opt]):
            scale *= 10
        profit = ints([round(v * scale) for v in raw_profit])
        weight = [ints(take(n)) for _ in range(m)]
        capacity = ints(take(m))
        problems.append(
            {
                "name": f"{prefix}-{k + 1:02d}",
                "profit": profit,
                "weight": weight,
                "capacity": capacity,
                "optimum": round(opt * scale),
                "profit_scale": scale,
            }
        )
    if pos != len(vals):
        raise ValueError(f"{path}: {len(vals) - pos} trailing values")
    return problems


def parse_mknap2(path: Path) -> list[dict]:
    """mknap2: blocks introduced by 'problem NAME.DAT', format m n, p, b, r, opt."""
    text = path.read_text()
    blocks = re.split(r"problem\s+(\S+)\.DAT", text)
    problems = []
    for name, body in zip(blocks[1::2], blocks[2::2], strict=True):
        parts = body.split("+++++++++++++++++++++++++++++", 2)
        body = parts[1] if len(parts) > 1 else parts[0]
        vals = ints(numbers(body))
        m, n = vals[0], vals[1]
        pos = 2
        profit = vals[pos : pos + n]
        pos += n
        capacity = vals[pos : pos + m]
        pos += m
        weight = [vals[pos + i * n : pos + (i + 1) * n] for i in range(m)]
        pos += m * n
        opt = vals[pos] if pos < len(vals) else 0
        if pos + 1 != len(vals):
            raise ValueError(f"{name}: {len(vals) - pos} trailing values")
        problems.append(
            {
                "name": name.lower(),
                "profit": profit,
                "weight": weight,
                "capacity": capacity,
                "optimum": opt,
            }
        )
    return problems


def parse_gap(path: Path, prefix: str) -> list[dict]:
    """gap1-12 and gapa-d: P, then per problem m n, cost (m x n), resource (m x n), b."""
    vals = ints(numbers(path.read_text()))
    (count,) = vals[:1]
    pos = 1
    problems = []
    for k in range(count):
        m, n = vals[pos : pos + 2]
        pos += 2
        value = [vals[pos + i * n : pos + (i + 1) * n] for i in range(m)]
        pos += m * n
        resource = [vals[pos + i * n : pos + (i + 1) * n] for i in range(m)]
        pos += m * n
        capacity = vals[pos : pos + m]
        pos += m
        problems.append(
            {
                "name": f"{prefix}-{k + 1}",
                "value": value,
                "resource": resource,
                "capacity": capacity,
            }
        )
    if pos != len(vals):
        raise ValueError(f"{path}: trailing values")
    return problems


def chu_beasley_results() -> tuple[dict[str, int], dict[str, float]]:
    """Best GA values and LP optima of mkcbres.txt, keyed by our names (5.100-00 -> cb1-01)."""
    text = (RAW / "mkcbres.txt").read_text()
    best_part, lp_part = text.split("LP optimal", 1)
    files = {v: k for k, v in CB_SIZES.items()}
    pattern = r"^(\d+\.\d+)-(\d+)\s+(\S+)\s*$"

    def table(part: str, conv):
        out = {}
        for size, k, value in re.findall(pattern, part, re.MULTILINE):
            if size in files:
                out[f"cb{files[size]}-{int(k) + 1:02d}"] = conv(value)
        return out

    return table(best_part, int), table(lp_part, float)


def problems() -> list[dict]:
    """Every instance as a dict: name, set, problem (mkp or gap), data, optimum, best_known."""
    out = []
    for p in parse_mknap_std(RAW / "mknap1.txt", "mknap1"):
        out.append(dict(p, set="mknap1", problem="mkp", source="mknap1.txt, Petersen 1967"))
    for p in parse_mknap2(RAW / "mknap2.txt"):
        out.append(dict(p, set="mknap2", problem="mkp", source="mknap2.txt"))
    best, lp = chu_beasley_results()
    for f, size in CB_SIZES.items():
        for p in parse_mknap_std(RAW / f"mknapcb{f}.txt", f"cb{f}"):
            name = p["name"]
            proved = optima.MKP.get(name)
            p.update(
                set=f"cb{f}",
                problem="mkp",
                source=f"mknapcb{f}.txt ({size}), Chu and Beasley 1998",
                optimum=proved or 0,
                best_known=max(best[name], optima.MKP_BEST.get(name, 0)),
                lp_published=lp[name],
            )
            out.append(p)
    for f in [*range(1, 13), "a", "b", "c", "d"]:
        for k, p in enumerate(parse_gap(RAW / f"gap{f}.txt", f"gap{f}")):
            if isinstance(f, int):
                p.update(maximise=True, optimum=GAP_OPTIMA[f][k], source=f"gap{f}.txt")
            else:
                value, proved = optima.GAP_AD[p["name"]]
                size = f"{len(p['capacity'])}x{len(p['value'][0])}"
                p.update(
                    maximise=False,
                    optimum=value if proved else 0,
                    best_known=value,
                    source=f"gap{f}.txt ({size}), Chu and Beasley 1997",
                )
            out.append(dict(p, set=f"gap{f}", problem="gap"))
    return out


# ---------------------------------------------------------------------------
# The linear system and the root duals


def linear_system(p: dict) -> tuple[list[int], list[list[int]], str, list[int], bool]:
    """(c, rows, senses, rhs, maximise) over 0/1 columns, as the LP models pass it."""
    if p["problem"] == "mkp":
        return p["profit"], p["weight"], "L" * len(p["capacity"]), p["capacity"], True
    m, n = len(p["capacity"]), len(p["value"][0])
    c = [p["value"][i][j] for i in range(m) for j in range(n)]  # column (i, j) is i * n + j
    rows = [[1 if jj == j else 0 for _ in range(m) for jj in range(n)] for j in range(n)]
    rows += [
        [p["resource"][i][jj] if ii == i else 0 for ii in range(m) for jj in range(n)]
        for i in range(m)
    ]
    return c, rows, "E" * n + "L" * m, [1] * n + p["capacity"], p["maximise"]


def root_lp(p: dict) -> tuple[float, list[float]]:
    """The root LP value (in the problem's sense) and its row duals for the maximisation."""
    import lpsolve

    c, rows, senses, rhs, maximise = linear_system(p)
    c_max = c if maximise else [-v for v in c]
    n = len(c)
    r = lpsolve.solve(c_max, rows, senses, rhs, [0] * n, [1] * n, maximise=True)
    if r.status != "optimal":
        raise SystemExit(f"{p['name']}: root LP {r.status}")
    return (r.objective if maximise else -r.objective), r.row_dual


def integer_cut(p: dict, y: list[float]) -> tuple[int, list[int]]:
    """The largest power-of-two scale S whose cut stays within LIMIT, and its duals Y."""
    c, rows, senses, rhs, maximise = linear_system(p)
    c = c if maximise else [-v for v in c]
    best = None
    for k in range(40):
        scale = 2**k
        big_y = []
        for s, v in zip(senses, y, strict=True):
            q = math.floor(v * scale) if s == "L" else round(v * scale)
            big_y.append(max(q, 0) if s == "L" else q)
        if cut_size(c, rows, rhs, scale, big_y) >= LIMIT:
            break
        best = (scale, big_y)
    if best is None:
        raise SystemExit(f"{p['name']}: no scale keeps the root cut within 2^30")
    return best


def reduced_costs(c, rows, scale, big_y) -> list[int]:
    m, n = len(rows), len(c)
    return [scale * c[j] - sum(big_y[i] * rows[i][j] for i in range(m)) for j in range(n)]


def cut_size(c, rows, rhs, scale, big_y) -> int:
    d = reduced_costs(c, rows, scale, big_y)
    cut_rhs = sum(a * b for a, b in zip(big_y, rhs, strict=True))
    z_max = sum(max(v, 0) for v in c)
    return max(
        abs(cut_rhs) + sum(map(abs, d)), scale * z_max, max(map(abs, d)), max(map(abs, big_y))
    )


def cut_bound(p: dict, scale: int, big_y: list[int]) -> int:
    """The bound the root cut proves on the internal maximisation (x in [0, 1])."""
    c, rows, _, rhs, maximise = linear_system(p)
    c = c if maximise else [-v for v in c]
    d = reduced_costs(c, rows, scale, big_y)
    total = sum(a * b for a, b in zip(big_y, rhs, strict=True)) + sum(max(v, 0) for v in d)
    return total // scale


def read_duals() -> dict[str, tuple[int, list[int]]]:
    if not DUALS.exists():
        return {}
    with DUALS.open(newline="") as fh:
        return {
            r["name"]: (int(r["scale"]), [int(v) for v in r["duals"].split()])
            for r in csv.DictReader(fh)
        }


def write_duals(table: dict[str, tuple[int, list[int]]]) -> None:
    with DUALS.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["name", "scale", "duals"])
        for name, (scale, big_y) in table.items():
            w.writerow([name, scale, " ".join(map(str, big_y))])


# ---------------------------------------------------------------------------
# Writers


def fmt_array(v) -> str:
    return "[" + ", ".join(str(x) for x in v) + "]"


def fmt_2d(rows, first: str, second: str) -> str:
    body = ",\n  ".join(", ".join(str(x) for x in r) for r in rows)
    return f"array2d({first}, {second}, [\n  {body}\n])"


def dzn(p: dict, scale: int, big_y: list[int]) -> str:
    bound = cut_bound(p, scale, big_y)
    bound = bound if p.get("maximise", True) else -bound
    head = [f"% {p['name']}: OR-Library ({p['source']})."]
    if p.get("profit_scale", 1) != 1:
        head.append(f"% Profits and optimum scaled by {p['profit_scale']} to make them integral.")
    head.append(f"% Bound proved by the root cut: {bound}.")
    lines = head
    if p["problem"] == "mkp":
        lines += [
            f"n_items = {len(p['profit'])};",
            f"n_dims = {len(p['capacity'])};",
            f"profit = {fmt_array(p['profit'])};",
            f"weight = {fmt_2d(p['weight'], '1..n_dims', '1..n_items')};",
            f"capacity = {fmt_array(p['capacity'])};",
            f"known_optimum = {p['optimum']};",
            f"best_known = {p.get('best_known', p['optimum'])};",
            f"root_dual_scale = {scale};",
            f"root_dual = {fmt_array(big_y)};",
        ]
    else:
        n = len(p["value"][0])
        lines += [
            f"n_agents = {len(p['capacity'])};",
            f"n_jobs = {n};",
            f'objective_sense = "{"max" if p["maximise"] else "min"}";',
            f"value = {fmt_2d(p['value'], '1..n_agents', '1..n_jobs')};",
            f"resource = {fmt_2d(p['resource'], '1..n_agents', '1..n_jobs')};",
            f"capacity = {fmt_array(p['capacity'])};",
            f"known_optimum = {p['optimum']};",
            f"best_known = {p.get('best_known', p['optimum'])};",
            f"root_dual_scale = {scale};",
            f"root_dual_job = {fmt_array(big_y[:n])};",
            f"root_dual_agent = {fmt_array(big_y[n:])};",
        ]
    return "\n".join(lines) + "\n"


def directory(problem: str) -> Path:
    return PUBLISHED / problem


def path_of(name: str) -> Path:
    """The converted .dzn of an instance: small/ if it is there, else published/."""
    small = SMALL / f"{name}.dzn"
    if small.exists():
        return small
    problem = "gap" if name.startswith("gap") else "mkp"
    return directory(problem) / f"{name}.dzn"


def convert(selected: list[dict] | None = None) -> None:
    duals = read_duals()
    for p in selected or problems():
        if p["name"] not in duals:
            raise SystemExit(f"{p['name']}: no root duals in {DUALS.name}; run `duals`")
        out = directory(p["problem"]) / f"{p['name']}.dzn"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(dzn(p, *duals[p["name"]]))


def compute_duals() -> None:
    """Recompute every instance's root duals with the pinned HiGHS and check them."""
    table = {}
    for p in problems():
        lp_value, y = root_lp(p)
        scale, big_y = integer_cut(p, y)
        bound = cut_bound(p, scale, big_y)
        internal = lp_value if p.get("maximise", True) else -lp_value
        # The rounded cut may only be slightly weaker than the LP bound.
        if bound < math.floor(internal - 1e-6) - max(1, abs(internal) * 1e-4):
            raise SystemExit(f"{p['name']}: root cut bound {bound} far below the LP {internal}")
        if "lp_published" in p and abs(lp_value - p["lp_published"]) > 1e-3 * abs(lp_value):
            raise SystemExit(
                f"{p['name']}: root LP {lp_value} but mkcbres.txt has {p['lp_published']}"
            )
        table[p["name"]] = (scale, big_y)
        print(f"{p['name']}: LP {lp_value:.3f}, S = {scale}, cut bound {bound}", flush=True)
    write_duals(table)


def small(check: bool) -> None:
    """Write (or, with check, compare) the instances of small/."""
    duals = read_duals()
    by_name = {p["name"]: p for p in problems()}
    stale = []
    for name in SMALL_NAMES:
        text = dzn(by_name[name], *duals[name])
        path = SMALL / f"{name}.dzn"
        if check:
            if not path.exists() or path.read_text() != text:
                stale.append(name)
        else:
            SMALL.mkdir(exist_ok=True)
            path.write_text(text)
    if stale:
        raise SystemExit(f"small/ differs from the conversion: {stale}")


def names(sets: list[str] | None = None) -> list[str]:
    """Instance names, optionally only those of the given sets, in a fixed order."""
    return [p["name"] for p in problems() if not sets or p["set"] in sets]


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="download, check and convert every instance")
    prep.add_argument("--from", dest="source", type=Path, help="copy the files from DIR instead")
    sub.add_parser("duals", help="recompute root_duals.csv with the pinned HiGHS")
    sm = sub.add_parser("small", help="write small/")
    sm.add_argument("--check", action="store_true", help="compare instead of writing")
    sub.add_parser("list", help="list the instances per set")
    a = ap.parse_args()
    if a.command == "prepare":
        fetch(a.source)
        convert()
        print(f"converted {len(problems())} instances into {PUBLISHED}")
    elif a.command == "duals":
        fetch()
        compute_duals()
    elif a.command == "small":
        fetch()
        small(a.check)
    else:
        sets: dict[str, list[str]] = {}
        for p in problems():
            sets.setdefault(p["set"], []).append(p["name"])
        for s, ns in sets.items():
            print(f"{s}: {len(ns)} ({ns[0]} .. {ns[-1]})")


if __name__ == "__main__":
    main()
