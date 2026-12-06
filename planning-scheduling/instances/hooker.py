#!/usr/bin/env python3
"""Download Hooker's planning and scheduling instances and convert them to MiniZinc data.

Source: https://johnhooker.tepper.cmu.edu/planningandscheduling.zip (where
http://public.tepper.cmu.edu/jnh/planningandscheduling.zip now redirects),
from John Hooker's instances page (SOURCES.md). The page states no licence, so
neither the archive nor anything converted from it is in git: each machine
downloads the archive, checks its SHA-256 sum and converts it. The archive
is read as data. Nothing in it is executed.

The OPL format: JobCount, MachineCount, machjob[m][j] = <p c f> (processing
time, resource use and cost of job j on facility m), Limit[m] (resource
capacity) and job[j] = <r d> (release time, deadline).

The root cut of the plain model (models/root-cut.mzn) needs the duals of the
root LP: one row per job and one energy row per facility and window that can
bind, as in models/ps-base.mzn. They are scaled by SCALE and rounded to
integers Y, with Y <= 0 on the energy rows. For any such Y, weak duality
makes the cut valid; the duals only decide its strength. HiGHS need not
return the same duals on every platform, so they are kept in root_duals.csv
(in git; numbers computed here, none of the instance data) and `prepare`
writes them out per instance. `duals` recomputes them with the pinned HiGHS
and rewrites the file. An instance whose root LP is infeasible is
infeasible; it gets the trivial cut with zero duals.

Output, none of it in git: published/raw/planningandscheduling.zip,
published/hooker/<name>.dzn and published/rootcut/<name>.dzn.

Usage:
    uv run python planning-scheduling/instances/hooker.py prepare [--from ZIP]
    uv run python planning-scheduling/instances/hooker.py duals
    uv run python planning-scheduling/instances/hooker.py list
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import re
import shutil
import ssl
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import validate

URL = "https://johnhooker.tepper.cmu.edu/planningandscheduling.zip"
SHA256 = "13988f37f7d272629099ef27c6771f0a7af3cd606952d5e1631f206db13f8bf7"
PUBLISHED = HERE / "published"
ZIP = PUBLISHED / "raw" / "planningandscheduling.zip"
HOOKER = PUBLISHED / "hooker"
ROOTCUT = PUBLISHED / "rootcut"
DUALS = HERE / "root_duals.csv"
SCALE = 2**10
NAME = re.compile(r"^(c|e|de|df)(\d+)j(\d+)m(\d+)\.dat$")
# df14j3m50.dat holds the generator's parameters, not an instance.
NOT_AN_INSTANCE = {"df14j3m50.dat"}


# ---------------------------------------------------------------------------
# Download and conversion


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tls() -> ssl.SSLContext:
    """certifi's roots: the site's root (SSL.com TLS RSA Root CA 2022) is missing from some
    system stores, macOS's /etc/ssl/cert.pem among them."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def fetch(source: Path | None = None) -> None:
    """The archive into published/raw, from Hooker's page or a local copy, checksummed."""
    if ZIP.exists() and sha256(ZIP) == SHA256:
        return
    ZIP.parent.mkdir(parents=True, exist_ok=True)
    tmp = ZIP.with_suffix(".part")
    if source is not None:
        shutil.copyfile(source, tmp)
    else:
        with urllib.request.urlopen(URL, timeout=120, context=tls()) as r:
            tmp.write_bytes(r.read())
    digest = sha256(tmp)
    if digest != SHA256:
        tmp.unlink()
        raise SystemExit(f"{URL}: SHA-256 {digest} differs from {SHA256}")
    tmp.replace(ZIP)


def parse(text: str) -> dict:
    """One OPL data file as the fields of a .dzn."""

    def field(name: str) -> str:
        m = re.search(rf"\b{name}\s*=\s*(.*?);", text, re.DOTALL)
        if not m:
            raise ValueError(f"no {name}")
        return m.group(1)

    n = int(field("JobCount"))
    m = int(field("MachineCount"))
    rows = re.findall(r"\[([^\[\]]*)\]", field("machjob"))
    if len(rows) != m:
        raise ValueError(f"machjob has {len(rows)} rows, expected {m}")
    triples = [
        [tuple(map(int, t)) for t in re.findall(r"<\s*(\d+)\s+(\d+)\s+(\d+)\s*>", row)]
        for row in rows
    ]
    if any(len(r) != n for r in triples):
        raise ValueError("a machjob row's length differs from JobCount")
    limit = [int(v) for v in re.findall(r"\d+", field("Limit"))]
    jobs = [tuple(map(int, t)) for t in re.findall(r"<\s*(\d+)\s+(\d+)\s*>", field("job"))]
    if len(limit) != m or len(jobs) != n:
        raise ValueError("Limit or job has the wrong length")
    return {
        "n_jobs": n,
        "n_machines": m,
        "duration": [[t[0] for t in r] for r in triples],
        "demand": [[t[1] for t in r] for r in triples],
        "cost": [[t[2] for t in r] for r in triples],
        "capacity": limit,
        "release": [r for r, _ in jobs],
        "deadline": [d for _, d in jobs],
    }


def _list(values) -> str:
    return "[" + ", ".join(str(v) for v in values) + "]"


def instance_dzn(name: str, d: dict) -> str:
    def arr2(key: str) -> str:
        rows = ",\n".join("  " + ", ".join(str(v) for v in r) for r in d[key])
        return f"{key} = array2d(1..n_machines, 1..n_jobs, [\n{rows}\n]);"

    return "\n".join(
        [
            f"% {name}: Hooker's planning and scheduling instance, converted by instances/hooker.py.",
            f"n_jobs = {d['n_jobs']};",
            f"n_machines = {d['n_machines']};",
            arr2("duration"),
            arr2("demand"),
            arr2("cost"),
            f"capacity = {_list(d['capacity'])};",
            f"release = {_list(d['release'])};",
            f"deadline = {_list(d['deadline'])};",
            "",
        ]
    )


def convert() -> list[str]:
    """Every instance of the archive into published/hooker; the names, sorted."""
    HOOKER.mkdir(parents=True, exist_ok=True)
    names = []
    with zipfile.ZipFile(ZIP) as z:
        for info in z.infolist():
            base = Path(info.filename).name
            if not NAME.match(base) or base in NOT_AN_INSTANCE:
                continue
            name = base[: -len(".dat")]
            d = parse(z.read(info).decode("latin-1"))
            (HOOKER / f"{name}.dzn").write_text(instance_dzn(name, d))
            names.append(name)
    return sorted(names)


def names() -> list[str]:
    """The converted instances, sorted by class, jobs, facilities and number."""

    def key(name: str):
        m = NAME.match(f"{name}.dat")
        return (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))

    return sorted((p.stem for p in HOOKER.glob("*.dzn")), key=key)


def path_of(name: str) -> Path:
    return HOOKER / f"{name}.dzn"


def rootcut_path_of(name: str) -> Path:
    return ROOTCUT / f"{name}.dzn"


# ---------------------------------------------------------------------------
# The root LP


def fits(d: dict, f: int, j: int) -> bool:
    return (
        d["duration"][f][j] <= d["deadline"][j] - d["release"][j]
        and d["demand"][f][j] <= d["capacity"][f]
    )


def inside(d: dict, a: int, b: int) -> list[int]:
    return [j for j in range(d["n_jobs"]) if d["release"][j] >= a and d["deadline"][j] <= b]


def windows(d: dict) -> list[tuple[int, int, int]]:
    """(facility, a, b), 0-based facility: windows whose fitting jobs' energy exceeds C (b - a)."""
    out = []
    for f in range(d["n_machines"]):
        for a in sorted(set(d["release"])):
            for b in sorted(set(d["deadline"])):
                if a >= b:
                    continue
                energy = sum(
                    d["duration"][f][j] * d["demand"][f][j]
                    for j in inside(d, a, b)
                    if fits(d, f, j)
                )
                if energy > d["capacity"][f] * (b - a):
                    out.append((f, a, b))
    return out


def root_lp(d: dict) -> dict:
    """The root LP's integer duals: {status, lp, windows, dual} (dual: jobs, then windows)."""
    import lpsolve

    n, m = d["n_jobs"], d["n_machines"]
    wins = windows(d)
    in_win = [set(inside(d, a, b)) for _, a, b in wins]
    columns, cost, ub = [], [], []
    for f in range(m):
        for j in range(n):
            col = [(j, 1)]
            energy = d["duration"][f][j] * d["demand"][f][j]
            for w, (wf, _, _) in enumerate(wins):
                if wf == f and j in in_win[w] and energy:
                    col.append((n + w, energy))
            columns.append(col)
            cost.append(d["cost"][f][j])
            ub.append(1 if fits(d, f, j) else 0)
    rhs = [1] * n + [d["capacity"][f] * (b - a) for f, a, b in wins]
    senses = "E" * n + "L" * len(wins)
    r = lpsolve.solve_columns(cost, columns, senses, rhs, [0] * len(cost), ub, maximise=False)
    if r.status != "optimal":
        return {"status": r.status, "lp": math.nan, "windows": [], "dual": [0] * n}
    y = [round(SCALE * v) for v in r.row_dual[:n]]
    y += [min(0, math.ceil(SCALE * v)) for v in r.row_dual[n:]]
    return {"status": "optimal", "lp": r.objective, "windows": wins, "dual": y}


def cut_bound(d: dict, cut: dict) -> int:
    """The lowest cost the cut allows over all 0/1 assignments, as the model computes it."""
    n = d["n_jobs"]
    y_job, y_win = cut["dual"][:n], cut["dual"][n:]
    constant = sum(y_job) + sum(
        y * d["capacity"][f] * (b - a) for y, (f, a, b) in zip(y_win, cut["windows"], strict=True)
    )
    lowest = constant
    for f in range(d["n_machines"]):
        for j in range(n):
            if not fits(d, f, j):
                continue
            reduced = SCALE * d["cost"][f][j] - y_job[j]
            for y, (wf, a, b) in zip(y_win, cut["windows"], strict=True):
                if wf == f and d["release"][j] >= a and d["deadline"][j] <= b:
                    reduced -= y * d["duration"][f][j] * d["demand"][f][j]
            lowest += min(0, reduced)
    return -(-lowest // SCALE)


DUAL_FIELDS = ["instance", "kind", "job", "machine", "from", "to", "dual"]


def write_duals(cuts: dict[str, dict]) -> None:
    with DUALS.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(DUAL_FIELDS)
        for name, cut in cuts.items():
            if cut["status"] != "optimal":
                w.writerow([name, "infeasible", "", "", "", "", ""])
                continue
            n = len(cut["dual"]) - len(cut["windows"])
            for j, y in enumerate(cut["dual"][:n]):
                w.writerow([name, "job", j + 1, "", "", "", y])
            for (f, a, b), y in zip(cut["windows"], cut["dual"][n:], strict=True):
                w.writerow([name, "window", "", f + 1, a, b, y])


def read_duals() -> dict[str, dict]:
    """root_duals.csv as {instance: {status, windows (0-based facility), dual}}."""
    cuts: dict[str, dict] = {}
    with DUALS.open(newline="") as fh:
        for row in csv.DictReader(fh):
            cut = cuts.setdefault(
                row["instance"], {"status": "optimal", "jobs": [], "windows": [], "wdual": []}
            )
            if row["kind"] == "infeasible":
                cut["status"] = "infeasible"
            elif row["kind"] == "job":
                cut["jobs"].append(int(row["dual"]))
            else:
                cut["windows"].append((int(row["machine"]) - 1, int(row["from"]), int(row["to"])))
                cut["wdual"].append(int(row["dual"]))
    return {
        name: {"status": c["status"], "windows": c["windows"], "dual": c["jobs"] + c["wdual"]}
        for name, c in cuts.items()
    }


def rootcut_dzn(name: str, d: dict, cut: dict) -> str:
    n = d["n_jobs"]
    dual = cut["dual"] if cut["status"] == "optimal" else [0] * n
    wins = cut["windows"] if cut["status"] == "optimal" else []
    note = (
        f"root-cut bound {cut_bound(d, cut)}"
        if cut["status"] == "optimal"
        else "the root LP is infeasible, so the instance is; zero duals"
    )
    return "\n".join(
        [
            f"% {name}: root LP duals for models/root-cut.mzn, from instances/root_duals.csv;",
            f"% {note}.",
            f"root_dual_scale = {SCALE};",
            f"root_dual_job = {_list(dual[:n])};",
            f"root_window_machine = {_list(f + 1 for f, _, _ in wins)};",
            f"root_window_from = {_list(a for _, a, _ in wins)};",
            f"root_window_to = {_list(b for _, _, b in wins)};",
            f"root_dual_window = {_list(dual[n:])};",
            "",
        ]
    )


def write_rootcuts(cuts: dict[str, dict]) -> None:
    ROOTCUT.mkdir(parents=True, exist_ok=True)
    for name in names():
        if name not in cuts:
            raise SystemExit(f"{name}: no root duals in {DUALS}; run `duals`")
        d = validate.parse_dzn(path_of(name))
        rootcut_path_of(name).write_text(rootcut_dzn(name, d, cuts[name]))


# ---------------------------------------------------------------------------
# Commands


def prepare(source: Path | None) -> None:
    fetch(source)
    converted = convert()
    write_rootcuts(read_duals())
    print(f"{len(converted)} instances in {HOOKER}, root cuts in {ROOTCUT}")


def duals() -> None:
    cuts = {}
    for name in names():
        d = validate.parse_dzn(path_of(name))
        cut = root_lp(d)
        cuts[name] = cut
        if cut["status"] == "optimal":
            bound = cut_bound(d, cut)
            if bound > math.ceil(cut["lp"] - 1e-6):
                raise SystemExit(f"{name}: cut bound {bound} above the LP value {cut['lp']}")
            print(f"{name}: LP {cut['lp']:.3f}, cut bound {bound}, {len(cut['windows'])} windows")
        else:
            print(f"{name}: root LP {cut['status']}")
    write_duals(cuts)
    write_rootcuts(cuts)
    print(f"wrote {DUALS}")


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="download (checksummed), convert, write the root cuts")
    prep.add_argument("--from", dest="source", type=Path, help="a copy of the archive")
    sub.add_parser("duals", help="recompute root_duals.csv with the pinned HiGHS")
    sub.add_parser("list", help="print the converted instances")
    args = p.parse_args()
    if args.command == "prepare":
        prepare(args.source)
    elif args.command == "duals":
        duals()
    else:
        print("\n".join(names()))


if __name__ == "__main__":
    main()
