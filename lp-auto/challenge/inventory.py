#!/usr/bin/env python3
"""Compile every challenge instance with and without the automatic LP relaxation.

    uv run python lp-auto/challenge/inventory.py run --name all --jobs 4
    uv run python lp-auto/challenge/inventory.py run --name smoke --years 2025 --limit 10
    uv run python lp-auto/challenge/inventory.py summary --name all

No solving: this step finds out, before any run, where the LP relaxation can
be built at all and what it costs. For each instance and solver it compiles
the instance twice, plain and with --lp-relax (default options, or --lp-options
as --lp-relax-options, such as `relax` for the relaxation library), with the
pinned compiler, under nice, with a wall-clock limit and a memory cap. A task
records, per compilation:

- the exit status, wall time, peak resident set (the compiler is one
  process; common.wrapper's MemoryWatch polls it) and whether a limit hit;
- every %%%mzn-stat line, which includes the compiler's lpRelax* fields:
  status, columns, rows, nonzeros, links, rcf, dropped constraints, time;
- the compiler's lp_relax warnings and the tail of stderr on failure.

It then checks that the LP compilation only adds the propagator to the plain
FlatZinc. Introduced variables are numbered differently, so it compares
structure: the number of constraints per predicate, of variables, of variable
arrays, and the solve item with names blanked. `structure_diff` lists every
difference beyond the expected ones: one blackbox constraint, one array of
columns, and per linked Boolean variable a bool2int and its integer variable.
The FlatZinc files are deleted afterwards.

A plain compilation that fails with MiniZinc 1.x syntax (LEGACY) is retried
with compat.mzn added, and the record's `compat` says so; the LP compilation
and every later run of that instance then use it too.

Records go to results/inventory/<name>/records/<solver>/<year>/<problem>/
<instance>.json, one per (instance, solver). A record made by the current
compiler build (compiler_id: the binary and its standard library) is kept, so
an interrupted run resumes; one from any other build is made again. `summary` writes inventory.csv next to them, one row
per (instance, solver), with the class each row falls in (CLASSES).
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import corpus

from common import solvers
from common.wrapper import MemoryWatch

RESULTS = HERE / "results" / "inventory"
MINIZINC = ROOT / "software" / "install" / "bin" / "minizinc"
# Each solver compiles with its own library, so each has its own rows.
SOLVERS = {
    "chuffed": solvers.CHUFFED,
    "gecode": solvers.GECODE,
    "huub": solvers.HUUB,
    "cpsat": solvers.CPSAT,
}
TIMEOUT_S = 600
MEM_CAP_MB = 16_000
STAT = re.compile(r"^%%%mzn-stat:? (\w+)=(.*)$")
COMPAT = HERE / "compat.mzn"
# Errors of MiniZinc 1.x syntax that compat.mzn covers.
LEGACY = re.compile(r"undefined identifier `is_output'|expects type ann, but type string given")

STDLIB = ROOT / "software" / "install" / "share" / "minizinc"


@functools.cache
def compiler_id() -> str:
    """A hash of the pinned compiler binary and its standard library.

    Every record carries it, and a record from another build is compiled
    again, so an inventory never mixes compiler versions.
    """
    h = hashlib.sha256(MINIZINC.read_bytes())
    for f in sorted(STDLIB.rglob("*.mzn")):
        h.update(str(f.relative_to(STDLIB)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


# The class of an (instance, solver) row, decided in this order.
CLASSES = {
    "plain-fails": "the plain model does not compile (out of scope)",
    "lp-breaks": "the plain model compiles, the LP compilation fails or hits a limit",
    "no-lp": "the LP compilation succeeds without adding the propagator (lpRelaxStatus)",
    "added": "the LP compilation adds the propagator",
}


def parse_stats(stdout: str) -> dict:
    out = {}
    for line in stdout.splitlines():
        m = STAT.match(line.strip())
        if m:
            k, v = m.groups()
            try:
                out[k] = json.loads(v)
            except json.JSONDecodeError:
                out[k] = v
    return out


def compile_once(
    inst: corpus.Instance,
    solver_id: str,
    lp: bool,
    fzn: Path,
    timeout_s: float,
    mem_cap_mb: float,
    compat: bool = False,
    lp_options: str = "",
) -> dict:
    """Compile one instance; the record of the compilation."""
    cmd = [
        "nice",
        "-n",
        "10",
        str(MINIZINC),
        "--solver",
        str(solvers.pinned_config(solver_id)),
        "-c",
        "-s",
        "--fzn",
        str(fzn),
        "--ozn",
        str(fzn.with_suffix(".ozn")),
    ]
    if lp:
        cmd.append("--lp-relax")
        if lp_options:
            cmd += ["--lp-relax-options", lp_options]
    if compat:
        cmd.append(str(COMPAT))
    cmd.append(str(corpus.CORPUS / inst.model))
    if inst.data:
        cmd.append(str(corpus.CORPUS / inst.data))
    t0 = time.perf_counter()
    with tempfile.TemporaryFile() as err:
        child = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            start_new_session=True,
            cwd=corpus.CORPUS / inst.model.rsplit("/", 1)[0],
        )
        watch = MemoryWatch(child.pid, int(mem_cap_mb * 2**20))
        watch.start()
        timed_out = False
        try:
            stdout, _ = child.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(child.pid, signal.SIGKILL)
            stdout, _ = child.communicate()
        watch.done.set()
        watch.join()
        err.seek(0)
        stderr = err.read().decode(errors="replace")
    stats = parse_stats(stdout or "")
    warnings = [l.strip() for l in stderr.splitlines() if "lp_relax" in l][:10]
    ok = child.returncode == 0 and not timed_out and not watch.memout and fzn.exists()
    return {
        "ok": ok,
        "returncode": child.returncode,
        "timeout": timed_out,
        "memout": watch.memout,
        "wall_s": round(time.perf_counter() - t0, 3),
        "peak_rss_mb": round(watch.peak_bytes / 2**20, 1),
        "fzn_bytes": fzn.stat().st_size if fzn.exists() else None,
        "stats": stats,
        "lp_warnings": [w[:500] for w in warnings],
        "stderr_tail": None if ok else stderr[-2000:],
    }


INTRODUCED = re.compile(r"X_INTRODUCED_\d+_")


def fzn_signature(path: Path) -> Counter:
    """Constraints per predicate, variables, variable arrays and the solve item, by count.

    Reads text FlatZinc, or the JSON FlatZinc of solvers whose config asks for it (Huub).
    """
    sig: Counter = Counter()
    with path.open(errors="replace") as fh:
        if fh.read(1) == "{":
            fh.seek(0)
            return _json_signature(json.load(fh))
        fh.seek(0)
        for line in fh:
            if line.startswith("constraint "):
                sig["constraint " + line[11:].split("(", 1)[0].strip()] += 1
            elif line.startswith("var "):
                sig["var"] += 1
            elif line.startswith("array") and " of var " in line:
                sig["var array"] += 1
            elif line.startswith("solve"):
                sig[INTRODUCED.sub("X", line.strip())[:200]] += 1
    return sig


def _json_signature(fzn: dict) -> Counter:
    """fzn_signature of JSON FlatZinc; a variable array is one with a variable element."""
    sig: Counter = Counter()
    for c in fzn.get("constraints", []):
        sig["constraint " + c["id"]] += 1
    sig["var"] = len(fzn.get("variables", {}))
    sig["var array"] = sum(
        any(isinstance(e, str) for e in a.get("a", [])) for a in fzn.get("arrays", {}).values()
    )
    solve = fzn.get("solve", {})
    key = f"solve {solve.get('method')} {json.dumps(solve.get('ann', []))}"
    sig[INTRODUCED.sub("X", key)[:200]] += 1
    return sig


def structure_diff(plain: Counter, lp: Counter) -> dict[str, list[int]]:
    """The differences between the signatures that the propagator does not explain."""
    diff = {k: [plain[k], lp[k]] for k in set(plain) | set(lp) if plain[k] != lp[k]}
    for k in [k for k in diff if k.startswith("constraint ") and k.endswith("_blackbox_bounds")]:
        if diff[k] == [0, 1]:
            del diff[k]
    if diff.get("var array", [0, 0])[1] - diff.get("var array", [0, 0])[0] == 1:
        del diff["var array"]
    # Linked Booleans: bool2int views, each with its integer variable
    b2i = diff.get("constraint bool2int", [0, 0])
    extra = b2i[1] - b2i[0]
    if extra > 0 and diff.get("var", [0, 0])[1] - diff.get("var", [0, 0])[0] == extra:
        del diff["constraint bool2int"], diff["var"]
    return diff


def record_path(name: str, solver: str, inst: corpus.Instance) -> Path:
    return RESULTS / name / "records" / solver / f"{inst.key}.json"


def task(
    name: str,
    solver: str,
    inst: corpus.Instance,
    timeout_s: float,
    mem_cap_mb: float,
    lp_options: str = "",
):
    out = record_path(name, solver, inst)
    with tempfile.TemporaryDirectory(prefix="lpinv-") as tmp:
        plain_fzn, lp_fzn = Path(tmp) / "plain.fzn", Path(tmp) / "lp.fzn"
        rec = {
            "key": inst.key,
            "year": inst.year,
            "problem": inst.problem,
            "model": inst.model,
            "data": inst.data,
            "solver": solver,
            "solver_id": SOLVERS[solver],
            "compiler": compiler_id(),
            "lp_options": lp_options,
        }
        args = (timeout_s, mem_cap_mb)
        rec["compat"] = False
        rec["plain"] = compile_once(inst, SOLVERS[solver], False, plain_fzn, *args)
        if not rec["plain"]["ok"] and LEGACY.search(rec["plain"]["stderr_tail"] or ""):
            rec["compat"] = True
            rec["plain"] = compile_once(inst, SOLVERS[solver], False, plain_fzn, *args, True)
        if rec["plain"]["ok"]:
            rec["lp"] = compile_once(
                inst, SOLVERS[solver], True, lp_fzn, *args, rec["compat"], lp_options
            )
            if rec["lp"]["ok"]:
                rec["structure_diff"] = structure_diff(
                    fzn_signature(plain_fzn), fzn_signature(lp_fzn)
                )
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_suffix(".json.tmp")
    tmp_out.write_text(json.dumps(rec, indent=1) + "\n")
    os.replace(tmp_out, out)
    return rec


def classify(rec: dict) -> str:
    if not rec["plain"]["ok"]:
        return "plain-fails"
    lp = rec.get("lp")
    if lp is None or not lp["ok"]:
        return "lp-breaks"
    return "added" if lp["stats"].get("lpRelaxStatus") == "added" else "no-lp"


def needs_run(path: Path, lp_options: str = "") -> bool:
    """No record yet, or one that another compiler build (compiler_id) or other LP options made."""
    if not path.exists():
        return True
    rec = json.loads(path.read_text())
    return rec.get("compiler") != compiler_id() or rec.get("lp_options", "") != lp_options


def run(args) -> None:
    corpus.check()
    insts = corpus.instances(args.years)
    if args.problems:
        insts = [i for i in insts if i.problem in args.problems]
    if args.limit:
        insts = insts[: args.limit]
    todo = [
        (s, i)
        for i in insts
        for s in args.solvers
        if needs_run(record_path(args.name, s, i), args.lp_options)
    ]
    print(
        f"{len(todo)} tasks to run ({len(insts)} instances x {len(args.solvers)} solvers)",
        flush=True,
    )
    done = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(task, args.name, s, i, args.timeout, args.mem_cap_mb, args.lp_options): (
                s,
                i,
            )
            for s, i in todo
        }
        for f in as_completed(futures):
            s, i = futures[f]
            done += 1
            try:
                rec = f.result()
                lp = rec.get("lp") or {}
                print(
                    f"[{done}/{len(todo)}] {s} {i.key}: {classify(rec)} "
                    f"{lp.get('stats', {}).get('lpRelaxStatus', '')} "
                    f"plain {rec['plain']['wall_s']} s lp {lp.get('wall_s', '-')} s",
                    flush=True,
                )
            except Exception as e:  # noqa: BLE001 -- a harness error, not a compiler one: report and go on
                print(f"[{done}/{len(todo)}] {s} {i.key}: HARNESS ERROR {e!r}", flush=True)


def summary(args) -> None:
    import pandas as pd

    rows = []
    for path in sorted((RESULTS / args.name / "records").rglob("*.json")):
        rec = json.loads(path.read_text())
        plain, lp = rec["plain"], rec.get("lp") or {}
        st = lp.get("stats", {})
        rows.append(
            {
                "key": rec["key"],
                "year": rec["year"],
                "problem": rec["problem"],
                "solver": rec["solver"],
                "compiler": rec.get("compiler"),
                "lp_options": rec.get("lp_options", ""),
                "class": classify(rec),
                "compat": rec.get("compat", False),
                "method": plain["stats"].get("method"),
                "lp_status": st.get("lpRelaxStatus"),
                "lp_columns": st.get("lpRelaxColumns"),
                "lp_rows": st.get("lpRelaxRows"),
                "lp_nonzeros": st.get("lpRelaxNonzeros"),
                "lp_links": st.get("lpRelaxLinks"),
                "lp_rcf": st.get("lpRelaxRcf"),
                "lp_dropped": st.get("lpRelaxDroppedConstraints"),
                "lp_inexact": st.get("lpRelaxInexactRows"),
                "lp_side_s": st.get("lpRelaxTime"),
                "plain_wall_s": plain["wall_s"],
                "lp_wall_s": lp.get("wall_s"),
                "plain_rss_mb": plain["peak_rss_mb"],
                "lp_rss_mb": lp.get("peak_rss_mb"),
                "plain_fzn_bytes": plain["fzn_bytes"],
                "lp_fzn_bytes": lp.get("fzn_bytes"),
                "lp_timeout": lp.get("timeout"),
                "lp_memout": lp.get("memout"),
                "structure_changed": None
                if "structure_diff" not in rec
                else bool(rec["structure_diff"]),
                "structure_diff": json.dumps(rec["structure_diff"])
                if rec.get("structure_diff")
                else None,
                "lp_warning": (lp.get("lp_warnings") or [None])[0],
                "plain_error": (plain.get("stderr_tail") or "")[-300:] or None,
                "lp_error": (lp.get("stderr_tail") or "")[-300:] or None,
            }
        )
    table = pd.DataFrame(rows)
    out = RESULTS / args.name / "inventory.csv"
    table.to_csv(out, index=False)
    print(f"{len(table)} rows -> {out}")
    if table.empty:
        return
    stale = int((table["compiler"] != compiler_id()).sum())
    if stale:
        print(f"warning: {stale} rows come from another compiler build; run `run` again")
    print(table.groupby(["solver", "class"]).size().unstack(fill_value=0).to_string())
    print(table.groupby(["solver", "lp_status"]).size().unstack(fill_value=0).to_string())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--name", required=True)
    r.add_argument("--years", type=int, nargs="+")
    r.add_argument("--problems", nargs="+")
    r.add_argument("--solvers", nargs="+", default=list(SOLVERS), choices=list(SOLVERS))
    r.add_argument("--limit", type=int, help="only the first N instances (a smoke test)")
    r.add_argument("--jobs", type=int, default=4)
    r.add_argument("--timeout", type=float, default=TIMEOUT_S, help="seconds per compilation")
    r.add_argument("--mem-cap-mb", type=float, default=MEM_CAP_MB)
    r.add_argument(
        "--lp-options", default="", help="--lp-relax-options for the LP compilation, e.g. relax"
    )
    s = sub.add_parser("summary")
    s.add_argument("--name", required=True)
    args = p.parse_args()
    run(args) if args.cmd == "run" else summary(args)


if __name__ == "__main__":
    main()
