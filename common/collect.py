"""Join one run set's raw results into a single table, one row per run.

A run set is a directory written by `common.bench.run`:

    run.json                    the run record (configurations, limit, cap)
    instances-submitted.csv     the instance list, one row per instance
    <row>_<config>_stats.yml    mzn-bench: final statistics and status
    <row>_<config>_sol.yml      mzn-bench: every solution, in order
    <row>_<config>_err.txt      mzn-bench on SLURM: a task that crashed
    side/<task>_<pid>.json      common/wrapper.py: memory, stderr, exit

mzn-bench numbers SLURM array tasks so that task - 1 = (row - 1) * C + c, for C
configurations in run.json's order and c the index of the configuration. That
is how a side file finds its run; the wrapper also records the configuration's
name, which is checked against the mapping.

The table's columns:

- problem, model, data_file, row, configuration, solver, task
- run_set, limit_s: from run.json (run_set only when bench.py recorded one)
- status (MiniZinc's), objective, method, time_s (mzn-bench's wall time for
  the whole run, compilation included), flat_time_s, solve_time_s
- solved_within_limit: the run proved its answer (optimum, unsatisfiable, or
  a solution of a satisfaction problem) and time_s is within the limit.
  MiniZinc does not stop compiling at the time limit, so a run whose
  compilation overran but which then finished quickly is not solved.
- outcome: solved, limit (finished without proof within the limit, or proved
  after it), memout, error, invalid, or missing
- effort: nodes or failures, whichever common.solvers.EFFORT_STATISTIC names
  for the solver; nodes and failures as reported
- peak_rss_mb (from the wrapper's wait4), memout, returncode, stderr_tail.
  memout is also set when SLURM's memory limit killed the task (its task log
  reports an oom_kill), such as when MiniZinc's compilation, which the
  wrapper's cap does not cover, grew past the SLURM request
- valid, invalid_reason: from the experiment's validator, run on every solution
- optimum_conflict: True when two configurations claim different optima for
  the same instance, which means one of them is wrong
- any extra columns the experiment's stderr parser returns
- trace, with keep_solutions: (time, solution) for every solution, in order,
  where solution holds the output variables as mzn-bench recorded them
"""

from __future__ import annotations

import csv
import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import yaml

from common.bench import RUN_RECORD, TASK_LOGS
from common.solvers import EFFORT_STATISTIC

# A validator gets the instance's row (problem, model, data_file) and one
# solution as mzn-bench recorded it (with "solution" holding the output
# variables), and returns None for a valid solution or the reason it is not.
Validator = Callable[[dict, dict], str | None]

# A stderr parser gets a run's stderr tail and returns extra columns.
StderrParser = Callable[[str], dict]

PROVED = {"OPTIMAL_SOLUTION", "UNSATISFIABLE", "ALL_SOLUTIONS"}


# PyYAML's C parser: on a 27 MB solution file it takes 12 s, ruamel's safe
# parser 98 s. PyYAML follows YAML 1.1, where a float needs a dot, so it reads
# a statistic such as `solveTime: 2e-05` as a string. The loader adds YAML
# 1.2's float rule, and then reads mzn-bench's files as ruamel does.
class _Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    pass


_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)[eE][-+]?[0-9]+$"),
    list("-+0123456789."),
)
_LOADER = _Loader


def _load_yaml(path: Path):
    try:
        return yaml.load(path.read_text(), Loader=_LOADER)
    except Exception as err:  # noqa: BLE001  (any parse error: a task killed mid-write)
        return {"_unreadable": f"{path.name}: {err}"}


def read_side_files(run_dir: Path) -> dict[int, dict]:
    """The wrapper's side file for each task; the latest if a task ran twice."""
    side = {}
    for path in sorted((run_dir / "side").glob("*.json")):
        try:
            record = json.loads(path.read_text())
            task = int(record["task"])
        except (ValueError, KeyError, json.JSONDecodeError):
            continue
        if task not in side or record["started"] > side[task]["started"]:
            side[task] = record
    return side


def command_validator(cmd: list[str], timeout_s: float = 60) -> Validator:
    """A validator that runs `cmd` with the instance and solution as JSON on stdin.

    The command gets {"instance": {...}, "solution": {...}} and exits 0 for a
    valid solution; otherwise its output is the reason.
    """

    def validate(instance: dict, solution: dict) -> str | None:
        payload = json.dumps({"instance": instance, "solution": solution}, default=str)
        proc = subprocess.run(
            cmd, check=False, input=payload, capture_output=True, text=True, timeout=timeout_s
        )
        if proc.returncode == 0:
            return None
        return (proc.stdout + proc.stderr).strip() or f"exit status {proc.returncode}"

    return validate


def _proved(status: str, method: str | None, has_solution: bool) -> bool:
    if status in PROVED:
        return True
    return status == "SATISFIED" and method == "satisfy" and has_solution


def collect(
    run_dir: Path,
    validator: Validator | None = None,
    stderr_parser: StderrParser | None = None,
    keep_solutions: bool = False,
) -> pd.DataFrame:
    """One run set's table, one row per (instance, configuration)."""
    run_dir = run_dir.resolve()
    record = json.loads((run_dir / RUN_RECORD).read_text())
    names: list[str] = record["configurations"]
    solvers: dict[str, str] = record.get("solvers", {})
    limit_s: float = record["timeout_s"]
    with Path(record["instances"]).open(newline="") as fh:
        instances = list(csv.DictReader(fh))
    side = read_side_files(run_dir)

    rows = []
    for row_number, instance in enumerate(instances, start=1):
        for c, name in enumerate(names):
            task = (row_number - 1) * len(names) + c + 1
            stem = run_dir / f"{row_number}_{name}"
            solver_id = solvers.get(name)
            out = {
                "problem": instance["problem"],
                "model": instance["model"],
                "data_file": instance["data_file"],
                "row": row_number,
                "configuration": name,
                "solver": solver_id,
                "task": task,
                "run_set": record.get("run_set"),
                "limit_s": limit_s,
            }
            stats_path = Path(f"{stem}_stats.yml")
            err_path = Path(f"{stem}_err.txt")
            stats = _load_yaml(stats_path) if stats_path.exists() else None
            solutions = []
            sol_path = Path(f"{stem}_sol.yml")
            if sol_path.exists():
                solutions = _load_yaml(sol_path) or []
                if isinstance(solutions, dict):  # unreadable
                    solutions = []

            status = (stats or {}).get("status", "MISSING")
            method = (stats or {}).get("method")
            time_s = (stats or {}).get("time")
            with_solution = [s for s in solutions if s.get("solution") is not None]
            out |= {
                "status": status,
                "objective": (stats or {}).get("objective"),
                "method": method,
                "time_s": time_s,
                "flat_time_s": (stats or {}).get("flatTime"),
                "solve_time_s": (stats or {}).get("solveTime"),
                "solutions": len(with_solution),
                "nodes": (stats or {}).get("nodes"),
                "failures": (stats or {}).get("failures"),
                "error": (stats or {}).get("error") or (stats or {}).get("_unreadable"),
            }
            if keep_solutions:
                out["trace"] = [(sol.get("time"), sol["solution"]) for sol in with_solution]
            effort_key = EFFORT_STATISTIC.get(solver_id or "")
            out["effort"] = out.get(effort_key) if effort_key else None
            if err_path.exists():
                out["error"] = err_path.read_text()[-2000:]

            s = side.get(task)
            if s is not None and s.get("configuration") not in (None, name):
                raise ValueError(
                    f"{run_dir}: task {task} side file is for {s['configuration']}, "
                    f"but run.json maps it to {name}"
                )
            log = run_dir / TASK_LOGS / f"{task}.log"
            oom_killed = log.exists() and "oom_kill" in log.read_text(errors="replace")
            out |= {
                "peak_rss_mb": s["peak_rss_bytes"] / 2**20 if s else None,
                "memout": bool(s and s["memout"]) or oom_killed,
                "returncode": s["returncode"] if s else None,
                "stderr_tail": s["stderr_tail"] if s else None,
            }
            if stderr_parser is not None and s is not None:
                out |= stderr_parser(s["stderr_tail"])

            reasons = []
            if validator is not None:
                for i, sol in enumerate(with_solution):
                    reason = validator(instance, sol)
                    if reason is not None:
                        reasons.append(f"solution {i + 1}: {reason}")
            out["valid"] = None if validator is None else not reasons
            out["invalid_reason"] = "; ".join(reasons) or None

            proved = _proved(status, method, bool(with_solution))
            out["solved_within_limit"] = bool(
                proved and time_s is not None and time_s <= limit_s and not reasons
            )
            if reasons:
                outcome = "invalid"
            elif out["memout"]:
                outcome = "memout"
            elif stats is None and not err_path.exists():
                outcome = "missing"
            elif status == "ERROR" or err_path.exists() or "_unreadable" in (stats or {}):
                outcome = "error"
            elif out["solved_within_limit"]:
                outcome = "solved"
            else:
                outcome = "limit"
            out["outcome"] = outcome
            rows.append(out)

    table = pd.DataFrame(rows)
    table["optimum_conflict"] = False
    optimal = table[table["status"] == "OPTIMAL_SOLUTION"]
    for row_number, group in optimal.groupby("row"):
        if group["objective"].nunique() > 1:
            table.loc[table["row"] == row_number, "optimum_conflict"] = True
    return table


def collect_tree(root: Path, pattern: str = "**/run.json", **kwargs) -> pd.DataFrame:
    """Every run set under `root` whose run.json matches `pattern`, as one table.

    The keyword arguments go to `collect`. An empty table when nothing matches.
    """
    tables = [collect(record.parent, **kwargs) for record in sorted(root.glob(pattern))]
    return pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()


def merge_imported(new: pd.DataFrame, old: pd.DataFrame, key: list[str]) -> pd.DataFrame:
    """New runs, and the imported runs of every cell (`key`) the new runs lack."""
    if old.empty:
        return new
    if new.empty:
        return old
    cells = set(new[key].itertuples(index=False, name=None))
    old = old[[k not in cells for k in old[key].itertuples(index=False, name=None)]]
    return pd.concat([new, old], ignore_index=True)
