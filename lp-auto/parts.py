#!/usr/bin/env python3
"""Which parts of a model make up its automatic LP relaxation, and what each part contributes.

The compiler's `attribute` option (`--lp-relax-options attribute`) gives every row and every
auxiliary column of the dumped LP the MiniZinc path that produced it: the chain of calls from a
top-level item of the model, through the standard and linear libraries, to the linear constraint
or variable. This tool groups the rows into parts by that path and measures each part.

A row's part is named by two things:

- the construct: the innermost call in the model's own files that is not a comprehension or
  wrapper (forall, sum, redundant_constraint, ...). A global (cumulative, alldifferent), an
  array access with a variable index (element), or `linear` when the model itself states a
  linear constraint;
- the route: the first predicate of the linear library on the way down, which is how the linear
  library linearises the construct (cumulative_time_decomp, array_var_int_element, ...).

Rows that no call stack produced come from the linear library's domain pass (MIPdomains), which
encodes a variable's domain with 0/1 indicators. They are attributed to the construct of the
encoded variable, with the route `domain encoding`. Rows that mention the objective column are
the part `objective`, which every LP below keeps.

For each part the tool reports its size (rows, auxiliary columns, nonzeros), how many of its rows
are big-M rows (an indicator column whose coefficient spans the rest of the row's range), and its
contribution to the root LP bound: the bound with every part, without the part, and with the part
alone (plus the objective rows), each solved with the pinned HiGHS. With `--optimum`, the
contributions are also given as the share of the gap between the trivial bound (the objective
rows alone) and the optimum.

The bounds use the LP's static column bounds, as the compiler leaves them. The propagator solves
the LP at nodes with the CP solver's current bounds, which are tighter, so these bounds are those
of the root before any propagation.

    parts.py model.mzn data.dzn [--solver gecode] [--optimum 546] [--items]
    parts.py --dump lp.json [--model model.mzn]
"""

from __future__ import annotations

import argparse
import ctypes
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STDLIB = ROOT / "software" / "install" / "share" / "minizinc"
MINIZINC = Path(os.environ.get("MINIZINC", ROOT / "software" / "install" / "bin" / "minizinc"))
TIME_LIMIT_S: float | None = None  # per LP solve; a solve that hits it has status time-limit


def _load_lpsolve():
    spec = importlib.util.spec_from_file_location("lpsolve", ROOT / "lp-relaxation" / "lpsolve.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


lpsolve = _load_lpsolve()

# Calls that only iterate or wrap: a construct is the innermost model call that is none of these.
WRAPPERS = {
    "forall",
    "exists",
    "sum",
    "product",
    "lin_exp",
    "bool2int",
    "redundant_constraint",
    "mzn_redundant_constraint",
    "symmetry_breaking_constraint",
    "mzn_symmetry_breaking_constraint",
    "implied_constraint",
    "assert",
    "trace",
}
# FlatZinc builtins: a model that calls one directly states a linear (or logical) constraint.
BUILTIN = re.compile(r"^(int|float|bool)_(lin_)?(eq|ne|le|lt|ge|gt|clause|and|or|xor|not)")


@dataclass
class Frame:
    file: str
    line: int
    kind: str
    name: str


def frames(path: str) -> list[Frame]:
    """The frames of a path in the compiler's text form, `file|l1|c1|l2|c2|kind[|name];...`. A
    path that common subexpression elimination shared holds several, separated by `;;`: the
    first is taken."""
    first = path.split(";;")[0]
    out = []
    for text in first.split(";"):
        parts = text.split("|")
        if len(parts) < 6:
            continue
        name = parts[6] if len(parts) > 6 else ""
        out.append(Frame(parts[0], int(parts[1]), parts[5], name))
    return out


def callee(name: str) -> str:
    """A call's name without the overloading prefix (`\\81@cumulative` is `cumulative`)."""
    return re.sub(r"^\\?\d+@", "", name)


def is_library(file: str) -> bool:
    return file.startswith(str(STDLIB)) or "/share/minizinc/" in file


@dataclass
class Attribution:
    construct: str
    route: str
    item: str  # file:line of the top-level item
    redundant: bool = False


def attribute(path: str) -> Attribution | None:
    fs = frames(path)
    if not fs:
        return None
    model = [f for f in fs if not is_library(f.file)]
    item = f"{Path(fs[0].file).name}:{fs[0].line}" if model else "library"
    redundant = any(callee(f.name) in {"redundant_constraint", "implied_constraint"} for f in fs)
    construct = None
    for f in reversed(model):
        if f.kind == "ca" and callee(f.name) not in WRAPPERS:
            construct = callee(f.name)
            break
    if construct is None or BUILTIN.match(construct):
        construct = "linear"
    route = ""
    for f in fs:
        if is_library(f.file) and "linear" in Path(f.file).name and f.kind == "ca":
            route = callee(f.name)
            break
    if not route:
        leaf = next((callee(f.name) for f in reversed(fs) if f.kind == "ca"), "")
        route = leaf if BUILTIN.match(leaf) else (leaf or "direct")
        if route.startswith(("int_lin", "float_lin")):
            route = "direct"
    return Attribution(construct, route, item, redundant)


@dataclass
class Part:
    key: tuple[str, str]
    rows: list[int] = field(default_factory=list)
    columns: set[int] = field(default_factory=set)
    items: set[str] = field(default_factory=set)
    big_m: int = 0
    redundant: int = 0


def is_binary(col: dict) -> bool:
    return col["kind"] == "I" and col["lb"] == 0 and col["ub"] == 1


def big_m(row: dict, cols: list[dict]) -> bool:
    """Whether a 0/1 column's coefficient spans the rest of the row's activity range: the row
    switches the rest on and off (an indicator with a big M)."""
    terms = row["terms"]
    for j, a in terms:
        if not is_binary(cols[j]) or abs(a) <= 1:
            continue
        rest = 0.0
        for k, b in terms:
            if k == j:
                continue
            lb, ub = cols[k]["lb"], cols[k]["ub"]
            if lb is None or ub is None:
                rest = math.inf
                break
            rest += abs(b) * (ub - lb)
        if rest > 1 and abs(a) >= 0.5 * rest:
            return True
    return False


def group(lp: dict) -> tuple[dict[tuple[str, str], Part], list[int]]:
    """Parts by (construct, route), and the objective rows."""
    cols, rows = lp["columns"], lp["rows"]
    linked = {link["column"] for link in lp["links"]}
    objective_cols = {j for j, _ in lp["objective"]}
    col_attr = {j: attribute(c.get("path", "")) for j, c in enumerate(cols)}
    parts: dict[tuple[str, str], Part] = {}
    objective_rows = []
    for i, row in enumerate(rows):
        js = [j for j, _ in row["terms"]]
        if objective_cols & set(js):
            objective_rows.append(i)
            continue
        attr = attribute(row.get("path", ""))
        if attr is None:
            # The domain pass: attribute to the encoded variable, the column with a path
            # (indicators have none), linked or not
            owner = next((col_attr[j] for j in js if col_attr[j] is not None), None)
            if owner is None:
                key = ("unattributed", "domain encoding")
            else:
                key = (owner.construct, "domain encoding")
            item = owner.item if owner else "?"
            redundant = False
        else:
            construct = attr.construct + (" (redundant)" if attr.redundant else "")
            key = (construct, attr.route)
            item = attr.item
            redundant = attr.redundant
        part = parts.setdefault(key, Part(key))
        part.rows.append(i)
        part.items.add(item)
        part.columns.update(j for j in js if j not in linked and j not in objective_cols)
        part.big_m += big_m(row, cols)
        part.redundant += redundant
    return parts, objective_rows


@dataclass
class Bound:
    status: str
    value: float
    iterations: int
    seconds: float


def solve(lp: dict, keep: set[int]) -> Bound:
    """The root LP over the rows in \\a keep (all columns, with their static bounds)."""
    lib = lpsolve.library()
    Int = lpsolve.Int
    cols, rows = lp["columns"], lp["rows"]
    n = len(cols)
    kept = [rows[i] for i in sorted(keep)]
    m = len(kept)
    by_col: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    for i, row in enumerate(kept):
        for j, a in row["terms"]:
            by_col[j].append((i, float(a)))
    starts, index, value = [], [], []
    for col in by_col:
        starts.append(len(index))
        for i, a in col:
            index.append(i)
            value.append(a)
    inf = math.inf
    cost = [0.0] * n
    for j, a in lp["objective"]:
        cost[j] = float(a)
    lb = [inf * -1 if c["lb"] is None else float(c["lb"]) for c in cols]
    ub = [inf if c["ub"] is None else float(c["ub"]) for c in cols]
    rlb = [-inf if r["sense"] == "L" else float(r["rhs"]) for r in kept]
    rub = [inf if r["sense"] == "G" else float(r["rhs"]) for r in kept]

    def doubles(v):
        return (ctypes.c_double * max(len(v), 1))(*v)

    def ints(v):
        return (Int * max(len(v), 1))(*v)

    h = lib.Highs_create()
    try:
        lib.Highs_setBoolOptionValue(h, b"output_flag", 0)
        if TIME_LIMIT_S is not None:
            lib.Highs_setDoubleOptionValue(h, b"time_limit", ctypes.c_double(TIME_LIMIT_S))
        lib.Highs_setIntOptionValue(h, b"threads", 1)
        lib.Highs_setIntOptionValue(h, b"random_seed", 0)
        sense = -1 if lp["sense"] == "max" else 1
        rc = lib.Highs_passLp(
            ctypes.c_void_p(h), Int(n), Int(m), Int(len(index)), Int(1), Int(sense),
            ctypes.c_double(lp.get("objective_offset", 0) or 0.0), doubles(cost), doubles(lb),
            doubles(ub), doubles(rlb), doubles(rub), ints(starts), ints(index), doubles(value),
        )  # fmt: skip
        if rc < 0:
            raise RuntimeError(f"HiGHS rejected the LP (status {rc})")
        start = time.perf_counter()
        lib.Highs_run(h)
        seconds = time.perf_counter() - start
        status = lpsolve.MODEL_STATUS.get(lib.Highs_getModelStatus(h), "other")
        iterations = Int(0)
        lib.Highs_getIntInfoValue(
            ctypes.c_void_p(h), b"simplex_iteration_count", ctypes.byref(iterations)
        )
        value_ = lib.Highs_getObjectiveValue(h) if status == "optimal" else math.nan
        return Bound(status, value_, iterations.value, seconds)
    finally:
        lib.Highs_destroy(h)


def compile_dump(files: list[str], solver: str, out: Path, options: str) -> None:
    opts = "attribute" + (f",{options}" if options else "")
    cmd = [
        str(MINIZINC), "--stdlib-dir", str(STDLIB), "--solver", solver, "-c",
        "--fzn", str(out.with_suffix(".fzn")), "--ozn", str(out.with_suffix(".ozn")),
        "--lp-relax", "--lp-relax-options", opts, "--lp-relax-dump", str(out), *files,
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not out.exists():
        sys.exit(f"compilation failed:\n{proc.stderr[-2000:]}")


def analyse(lp: dict, optimum: float | None, by_item: bool) -> dict:
    if lp.get("status") not in (None, "added"):
        sys.exit(f"no LP: {lp.get('status')} ({lp.get('message', '')})")
    parts, objective_rows = group(lp)
    everything = set(range(len(lp["rows"])))
    base = set(objective_rows)
    full = solve(lp, everything)
    trivial = solve(lp, base)
    sign = -1 if lp["sense"] == "max" else 1  # a larger sign*bound is a stronger bound

    def share(delta: float) -> float | None:
        if optimum is None:
            return None
        gap = sign * (optimum - trivial.value)
        return delta / gap if gap > 0 else None

    gain = sign * (full.value - trivial.value)  # what the LP adds over the objective rows

    def of_gain(delta: float) -> float | None:
        return delta / gain if gain > 1e-9 else None

    rows_out = []
    groups: dict[str, list[int]] = {}
    for key, part in parts.items():
        groups[" / ".join(key)] = part.rows
    if by_item:
        items: dict[str, list[int]] = defaultdict(list)
        for part in parts.values():
            for i in part.rows:
                attr = attribute(lp["rows"][i].get("path", ""))
                items[attr.item if attr else "domain encoding"].append(i)
        groups = {f"item {k}": v for k, v in items.items()}
    for name, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        rs = set(rows)
        without = solve(lp, everything - rs)
        alone = solve(lp, base | rs)
        part = next((p for k, p in parts.items() if " / ".join(k) == name), None)
        nnz = sum(len(lp["rows"][i]["terms"]) for i in rows)
        rows_out.append(
            {
                "part": name,
                "rows": len(rows),
                "aux_columns": len(part.columns) if part else None,
                "nonzeros": nnz,
                "big_m_rows": part.big_m if part else None,
                "redundant_rows": part.redundant if part else None,
                "items": len(part.items) if part else None,
                "without": without.value,
                "alone": alone.value,
                "loss_without": sign * (full.value - without.value),
                "gain_alone": sign * (alone.value - trivial.value),
                "share_without": share(sign * (full.value - without.value)),
                "share_alone": share(sign * (alone.value - trivial.value)),
                "of_gain_without": of_gain(sign * (full.value - without.value)),
                "of_gain_alone": of_gain(sign * (alone.value - trivial.value)),
                "iterations_without": without.iterations,
                "seconds_without": without.seconds,
            }
        )
    return {
        "sense": lp["sense"],
        "rows": len(lp["rows"]),
        "columns": len(lp["columns"]),
        "links": len(lp["links"]),
        "objective_rows": len(objective_rows),
        "bound": full.value,
        "bound_status": full.status,
        "iterations": full.iterations,
        "seconds": full.seconds,
        "trivial_bound": trivial.value,
        "optimum": optimum,
        "gap_closed": share(sign * (full.value - trivial.value)),
        "lp_gain": gain,
        "parts": rows_out,
    }


def fmt(v, width=9, digits=2) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "-".rjust(width)
    if isinstance(v, float):
        return f"{v:{width}.{digits}f}"
    return str(v).rjust(width)


def report(res: dict) -> None:
    print(
        f"LP: {res['rows']} rows, {res['columns']} columns, {res['links']} links, "
        f"sense {res['sense']}; root bound {res['bound']:.4g} ({res['bound_status']}, "
        f"{res['iterations']} iterations, {res['seconds'] * 1000:.0f} ms); objective rows "
        f"alone {res['trivial_bound']:.4g}"
        + (
            f"; optimum {res['optimum']:g}, gap closed {res['gap_closed']:.1%}"
            if res["gap_closed"] is not None
            else ""
        )
    )
    shares = res["optimum"] is not None
    head = ["rows", "aux cols", "nonzeros", "big-M", "ms w/o", "loss w/o", "gain alone"]
    if shares:
        head += ["% w/o", "% alone"]
    print(f"{'part':<52}" + "".join(h.rjust(11) for h in head))
    for p in res["parts"]:
        cells = [p["rows"], p["aux_columns"], p["nonzeros"], p["big_m_rows"]]
        cells += [round(p["seconds_without"] * 1000), p["loss_without"], p["gain_alone"]]
        line = f"{p['part'][:51]:<52}" + "".join(fmt(c, 11) for c in cells)
        if shares:
            for k in ("share_without", "share_alone"):
                line += fmt(None if p[k] is None else 100 * p[k], 11, 1)
        print(line)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("files", nargs="*", help="model and data files")
    ap.add_argument("--dump", type=Path, help="analyse this attributed LP dump instead")
    ap.add_argument("--solver", default="gecode")
    ap.add_argument("--options", default="", help="further --lp-relax-options")
    ap.add_argument(
        "--optimum",
        type=float,
        help="known optimum, for the gap shares (default: the data's known_optimum)",
    )
    ap.add_argument("--items", action="store_true", help="group by top-level item instead")
    ap.add_argument("--json", type=Path, help="write the result as JSON")
    args = ap.parse_args()
    if args.dump is None:
        if not args.files:
            ap.error("give a model (and data), or --dump")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "lp.json"
            compile_dump(args.files, args.solver, out, args.options)
            lp = json.loads(out.read_text())
    else:
        lp = json.loads(args.dump.read_text())
    if args.optimum is None:
        # The published instances carry their optimum as `known_optimum = n;`
        for f in args.files:
            m = re.search(r"known_optimum\s*=\s*(-?\d+)\s*;", Path(f).read_text(errors="replace"))
            if m:
                args.optimum = float(m.group(1))
    if not any(r.get("path") for r in lp["rows"]):
        sys.exit("the dump has no paths: compile with --lp-relax-options attribute")
    res = analyse(lp, args.optimum, args.items)
    report(res)
    if args.json:
        args.json.write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
