"""The wrapper measures a toy allocator's peak, classifies a memout, keeps stderr,
and outlives the signals MiniZinc sends to its process group."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

WRAPPER = Path(__file__).resolve().parent.parent / "wrapper.py"

# The toy allocator: touch MB megabytes, write two lines to stderr, hold the
# memory for HOLD seconds, exit with STATUS.
ALLOCATOR = """
import sys, time
mb, hold, status = int(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
print("allocator: start", file=sys.stderr, flush=True)
block = bytearray(b"\\x01") * (mb * 2**20)
print("allocator: holding", mb, "MB", file=sys.stderr, flush=True)
time.sleep(hold)
sys.exit(status)
"""

# Interpreter start-up and the allocator's own copies: what is resident on top
# of the block. Measured at 8-15 MB on macOS and Linux; the bound is loose.
BASELINE_MAX_MB = 40


def run_wrapper(tmp_path: Path, args: list[str], cap_mb: float | None = None, **kw):
    env = {
        **os.environ,
        "BB_SIDE_DIR": str(tmp_path / "side"),
        "SLURM_ARRAY_TASK_ID": "7",
        "BB_CONFIG": "toy",
    }
    env.pop("BB_MEM_CAP_MB", None)
    if cap_mb is not None:
        env["BB_MEM_CAP_MB"] = str(cap_mb)
    return subprocess.Popen(
        [sys.executable, str(WRAPPER), *args],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **kw,
    )


def side_file(tmp_path: Path) -> dict:
    files = list((tmp_path / "side").glob("7_*.json"))
    assert len(files) == 1, files
    return json.loads(files[0].read_text())


@pytest.fixture
def allocator(tmp_path: Path) -> Path:
    path = tmp_path / "allocator.py"
    path.write_text(ALLOCATOR)
    return path


@pytest.mark.parametrize("mb", [50, 200])
def test_peak_matches_allocation(tmp_path, allocator, mb):
    proc = run_wrapper(tmp_path, [sys.executable, str(allocator), str(mb), "0", "0"])
    _, err = proc.communicate(timeout=60)
    assert proc.returncode == 0, err
    record = side_file(tmp_path)
    peak_mb = record["peak_rss_bytes"] / 2**20
    assert mb <= peak_mb <= mb + BASELINE_MAX_MB
    assert record["memout"] is False
    assert record["configuration"] == "toy"
    assert record["task"] == "7"


def test_memout_is_classified(tmp_path, allocator):
    proc = run_wrapper(tmp_path, [sys.executable, str(allocator), "300", "10", "0"], cap_mb=100)
    _, err = proc.communicate(timeout=60)
    record = side_file(tmp_path)
    assert record["memout"] is True
    assert record["returncode"] == -signal.SIGKILL
    assert proc.returncode == 1
    assert b"memory cap of 100 MB" in err
    assert record["wall_s"] < 10  # killed, not left to finish


def test_stderr_is_passed_through_and_kept(tmp_path, allocator):
    proc = run_wrapper(tmp_path, [sys.executable, str(allocator), "1", "0", "3"])
    _, err = proc.communicate(timeout=60)
    assert proc.returncode == 3  # the solver's own exit status
    assert b"allocator: holding 1 MB" in err
    tail = side_file(tmp_path)["stderr_tail"]
    assert "allocator: start" in tail and "allocator: holding 1 MB" in tail


def test_stderr_tail_is_bounded(tmp_path):
    script = tmp_path / "noisy.py"
    script.write_text("import sys\nfor i in range(20000): print('line', i, file=sys.stderr)\n")
    proc = run_wrapper(tmp_path, [sys.executable, str(script)])
    proc.communicate(timeout=60)
    tail = side_file(tmp_path)["stderr_tail"]
    assert len(tail.encode()) <= 64 * 1024
    assert tail.rstrip().endswith("line 19999")


def test_stdout_is_the_solvers(tmp_path):
    proc = run_wrapper(tmp_path, [sys.executable, "-c", "print('----------')"])
    out, _ = proc.communicate(timeout=60)
    assert out == b"----------\n"


def test_group_signal_stops_solver_and_side_file_is_written(tmp_path):
    # MiniZinc puts the solver in its own process group and signals the group.
    script = tmp_path / "sleeper.py"
    script.write_text(
        "import signal, sys, time\n"
        "signal.signal(signal.SIGINT, lambda *_: (print('stopping', file=sys.stderr), "
        "sys.exit(0)))\n"
        "print('ready', file=sys.stderr, flush=True)\n"
        "time.sleep(30)\n"
    )
    proc = run_wrapper(tmp_path, [sys.executable, str(script)], start_new_session=True)
    assert proc.stderr.readline() == b"ready\n"
    os.killpg(proc.pid, signal.SIGINT)
    proc.wait(timeout=20)
    assert proc.returncode == 0
    record = side_file(tmp_path)
    assert record["returncode"] == 0
    assert "stopping" in record["stderr_tail"]
    assert record["stderr_tail"].count("stopping") == 1  # delivered once, not forwarded too


def test_no_side_dir_means_no_side_file(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "BB_SIDE_DIR"}
    proc = subprocess.run(
        [sys.executable, str(WRAPPER), sys.executable, "-c", "pass"],
        check=False,
        env=env,
        cwd=tmp_path,
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 0
    assert list(tmp_path.iterdir()) == []


def test_usage_without_arguments():
    proc = subprocess.run(
        [sys.executable, str(WRAPPER)], check=False, capture_output=True, timeout=60
    )
    assert proc.returncode == 2
