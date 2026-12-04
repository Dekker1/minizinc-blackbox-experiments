"""The blackbox wire protocol, shared by every benchmark's oracle.

One request line per propagation:  `<ints>;<floats>\\n`  in, same shape out.
Flush after each response, loop until stdin hits EOF.

Identical under ``::blackbox_exec("python3", ["bb/x.py", ...])`` and under
``::blackbox_dll("bbshim", ["python3", "bb/x.py", ...])`` -- see FINDINGS.md #2
for why Gecode needs the latter.

Deliberately light on imports: this module is loaded by the subprocess, which
should start as fast as possible.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Sequence


def _write_counters(fields: dict) -> None:
    """Leave the evaluation counts somewhere the analysis can find them.

    They cannot be reported any other way: the solver ignores our stderr, and
    the counts belong to a subprocess mzn-bench never sees. `SLURM_ARRAY_TASK_ID`
    identifies which (instance, configuration) pair this run is -- mzn-bench sets
    it per task on SLURM *and* sets it itself when looping locally, so the same
    labelling works in both modes. The pid keeps parallel workers from colliding,
    since a solver running with -p gives each worker its own blackbox.
    """
    directory = os.environ.get("BB_STATS_DIR")
    if not directory:
        return
    task = os.environ.get("SLURM_ARRAY_TASK_ID", "local")
    path = os.path.join(directory, f"bbstats_{task}_{os.getpid()}.json")
    try:
        os.makedirs(directory, exist_ok=True)
        with open(path, "w") as f:
            json.dump({"task": task, "pid": os.getpid(), **fields}, f)
    except OSError as err:  # never take the run down over bookkeeping
        print(f"bb: could not write counters: {err}", file=sys.stderr)


def serve(
    fn: Callable[[list[int], list[float]], Sequence[float]],
    *,
    log: bool = True,
    extra: Callable[[], dict] | None = None,
) -> None:
    """Run the request/response loop, dispatching each request to `fn`.

    `fn` receives the integer and float inputs and returns the output values.
    Integers are emitted as integers; anything else as a float, which keeps a
    single callback usable for both int and float output channels.

    Set BB_LOG=0 to silence the per-call log. The log goes to stderr, which the
    solver ignores; the counters that matter are written by `_write_counters`.
    """
    if os.environ.get("BB_LOG") == "0":
        log = False

    calls = 0
    spent = 0.0

    def counters() -> dict:
        fields = {"calls": calls, "eval_seconds": round(spent, 6)}
        return fields | (extra() if extra is not None else {})

    try:
        for line in sys.stdin:
            int_seg, _, float_seg = line.partition(";")
            ints = [int(t) for t in int_seg.split(",") if t.strip()]
            floats = [float(t) for t in float_seg.split(",") if t.strip()]

            t0 = time.perf_counter()
            out = fn(ints, floats)
            spent += time.perf_counter() - t0
            calls += 1

            sys.stdout.write(
                ",".join(f"{v:d}" if isinstance(v, int) else repr(float(v)) for v in out) + ";\n"
            )
            sys.stdout.flush()
            if log:
                print(
                    "bb " + " ".join(f"{k}={v}" for k, v in counters().items()),
                    file=sys.stderr,
                    flush=True,
                )
    finally:
        # Also on SIGPIPE or a killed solver: a partial count beats none.
        _write_counters(counters())


def demo() -> None:
    """Self-check for the parsing and formatting, without touching stdin."""
    import io
    from contextlib import redirect_stdout

    seen = []

    def fn(ints, floats):
        seen.append((ints, floats))
        return [sum(ints), 0.5]

    sys.stdin = io.StringIO("1,2,3;0.25\n;\n")
    buf = io.StringIO()
    with redirect_stdout(buf):
        serve(fn, log=False)

    assert seen == [([1, 2, 3], [0.25]), ([], [])], seen
    assert buf.getvalue() == "6,0.5;\n0,0.5;\n", repr(buf.getvalue())
    print("protocol ok")


if __name__ == "__main__":
    demo()
