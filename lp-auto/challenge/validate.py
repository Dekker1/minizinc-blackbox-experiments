#!/usr/bin/env python3
"""Check challenge solutions by re-solving the original model with them fixed.

    uv run python lp-auto/challenge/validate.py prefetch --name screen --jobs 8

A challenge model has no hand-written checker, so a solution is checked by the
model itself: the pinned compiler and plain Gecode, without --lp-relax, solve
the instance (with compat.mzn when the run used it) with the solution's
output variables given as JSON data. The solution is valid when that re-solve
finds a solution, and, for an optimisation problem, proves the same objective
value. The LP relaxation, its compiler pass and the run's solver take no part,
so neither can make a wrong solution pass.

Float variables are left free: a printed float need not satisfy the model's
float constraints exactly, and the re-solve finds values that do. Integers,
Booleans, sets and enums (strings in the recorded solution) are fixed. When a
model has unfixed variables, the re-solve proves the best completion of the
fixed part; that equals the recorded objective for a correct solution, since
the recorded solution is itself a completion and the solvers print their
objective with the same model. A float objective is compared with a relative
tolerance.

A re-solve that hits its own limit (CHECK_TIMEOUT_S) leaves the solution
unverified, not invalid; the analysis reports those separately.

Every check is cached in results/validation.jsonl, keyed by the instance and
the solution, so a solution found by several configurations is checked once,
and `prefetch` runs the checks of a whole run in parallel before the analysis
reads them.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from ruamel.yaml import YAML

from common import solvers

MINIZINC = ROOT / "software" / "install" / "bin" / "minizinc"
CHECKER = "org.gecode.gecode"
CHECK_TIMEOUT_S = 120
CACHE = HERE / "results" / "validation.jsonl"
UNVERIFIED = "unverified"  # prefix of the reason when the re-solve hit its limit
FLOAT_TOL = 1e-6

_yaml = YAML(typ="safe")
_lock = threading.Lock()
_cache: dict[str, str | None] | None = None
_interfaces: dict[tuple[str, str], dict] = {}


def _load_cache() -> dict[str, str | None]:
    global _cache
    if _cache is None:
        _cache = {}
        if CACHE.exists():
            for line in CACHE.read_text().splitlines():
                rec = json.loads(line)
                _cache[rec["key"]] = rec["reason"]
    return _cache


def _store(key: str, reason: str | None) -> None:
    with _lock:
        _load_cache()[key] = reason
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with CACHE.open("a") as fh:
            fh.write(json.dumps({"key": key, "reason": reason}) + "\n")


def _files(instance: dict) -> tuple[list[str], list[str]]:
    models = [f for f in instance["model"].split(":") if f]
    data = [f for f in (instance.get("data_file") or "").split(":") if f]
    return models, data


def interface(instance: dict) -> dict:
    """The model interface (output variable types, method) of an instance."""
    models, data = _files(instance)
    key = (instance["model"], instance.get("data_file") or "")
    with _lock:
        if key in _interfaces:
            return _interfaces[key]
    proc = subprocess.run(
        [
            str(MINIZINC),
            "--solver",
            str(solvers.pinned_config(CHECKER)),
            "--model-interface-only",
            *models,
            *data,
        ],
        check=True,
        capture_output=True,
        text=True,
        cwd=Path(models[-1]).parent,
    )
    result = json.loads(proc.stdout)
    with _lock:
        _interfaces[key] = result
    return result


def _encode(value):
    """A recorded solution value as MiniZinc JSON data."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, str):
        return {"e": value}
    if isinstance(value, (set, frozenset)):
        return {"set": [_encode(v) for v in sorted(value, key=lambda v: (str(type(v)), v))]}
    if isinstance(value, dict):  # ruamel's !!set loads as a dict of None values
        return {"set": [_encode(v) for v in sorted(value)]}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    return value


def solution_data(instance: dict, solution: dict) -> dict:
    """The fixed part of a solution: every non-float output variable."""
    outputs = interface(instance).get("output", {})
    data = {}
    for name, value in solution.items():
        if name in ("objective", "_objective", "_output_item", "_checker"):
            continue
        typ = outputs.get(name)
        if typ is None or typ.get("type") == "float":
            continue
        data[name] = _encode(value)
    return data


def _same(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        return math.isclose(float(a), float(b), rel_tol=FLOAT_TOL, abs_tol=FLOAT_TOL)
    return a == b


def check(instance: dict, solution: dict) -> str | None:
    """Re-solve with the solution fixed; None when valid, else the reason."""
    models, data = _files(instance)
    fixed = solution_data(instance, solution)
    method = interface(instance).get("method", "sat")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(fixed, fh)
        sol_file = fh.name
    try:
        proc = subprocess.run(
            [
                "nice",
                "-n",
                "10",
                str(MINIZINC),
                "--solver",
                str(solvers.pinned_config(CHECKER)),
                "--output-mode",
                "json",
                "--output-objective",
                "--time-limit",
                str(CHECK_TIMEOUT_S * 1000),
                *models,
                *data,
                sol_file,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT_S * 3,
            cwd=Path(models[-1]).parent,
        )
    except subprocess.TimeoutExpired:
        return f"{UNVERIFIED}: the check's compilation did not finish"
    finally:
        Path(sol_file).unlink(missing_ok=True)
    out = proc.stdout
    if "=====UNSATISFIABLE=====" in out:
        return "the model has no solution that extends this one"
    if proc.returncode != 0 and "----------" not in out:
        return f"the check failed: {(proc.stderr or out).strip()[-400:]}"
    if "----------" not in out:
        return f"{UNVERIFIED}: no solution within {CHECK_TIMEOUT_S} s"
    if method == "sat":
        return None
    if "==========" not in out:
        return f"{UNVERIFIED}: the completion's optimum was not proved within {CHECK_TIMEOUT_S} s"
    last = out.rsplit("----------", 1)[0].rsplit("----------", 1)[-1]
    found = json.loads(last[last.index("{") :])["_objective"]
    claimed = solution.get("objective", solution.get("_objective"))
    if claimed is None:
        return "the solution records no objective"
    if not _same(found, claimed):
        return f"objective {claimed} recorded, the model gives {found}"
    return None


def cache_key(instance: dict, solution: dict) -> str:
    payload = json.dumps(
        [
            instance["model"],
            instance.get("data_file") or "",
            {k: _encode(v) for k, v in sorted(solution.items())},
        ],
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def validate(instance: dict, sol: dict) -> str | None:
    """The collector's validator: `sol` is one mzn-bench solution record."""
    solution = sol["solution"]
    key = cache_key(instance, solution)
    cache = _load_cache()
    if key in cache:
        return cache[key]
    reason = check(instance, solution)
    _store(key, reason)
    return reason


def pending(run_dirs: list[Path]) -> list[tuple[dict, dict]]:
    """Every (instance, solution) of the runs that the cache lacks, once each."""
    cache = _load_cache()
    todo, seen = [], set()
    for run_dir in run_dirs:
        record = json.loads((run_dir / "run.json").read_text())
        with Path(record["instances"]).open(newline="") as fh:
            instances = list(csv.DictReader(fh))
        for row, instance in enumerate(instances, start=1):
            for name in record["configurations"]:
                path = run_dir / f"{row}_{name}_sol.yml"
                if not path.exists():
                    continue
                try:
                    sols = _yaml.load(path.read_text()) or []
                except Exception:  # noqa: BLE001, S112 -- a run killed mid-write; the collector reports it
                    continue
                for sol in sols:
                    if not isinstance(sol, dict) or sol.get("solution") is None:
                        continue
                    key = cache_key(instance, sol["solution"])
                    if key not in cache and key not in seen:
                        seen.add(key)
                        todo.append((instance, sol))
    return todo


def prefetch(run_dirs: list[Path], jobs: int) -> None:
    todo = pending(run_dirs)
    print(f"{len(todo)} solutions to check", flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, reason in enumerate(pool.map(lambda t: validate(*t), todo), start=1):
            if reason is not None or i % 100 == 0:
                print(f"[{i}/{len(todo)}] {reason or 'ok'}", flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("prefetch", help="check every solution of a bench.py run")
    f.add_argument("--name", required=True, help="the bench.py run")
    f.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    runs = sorted((HERE / "results" / "runs" / args.name).glob("*/run.json"))
    prefetch([r.parent for r in runs], args.jobs)


if __name__ == "__main__":
    main()
