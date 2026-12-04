"""Run a FlatZinc solver and record what mzn-bench cannot see.

mzn-bench discards the solver's stderr, where the blackbox call counters are,
and measures no memory. MiniZinc runs this script in place of the solver
binary (the generated solver configs from `common.solvers.wrapped_solver`
point at a shim that calls it), and it runs the real binary as its child:

    wrapper.py <real solver binary> <solver arguments...>

The child's stdout is inherited, so MiniZinc reads the solver's output
directly. Its stderr is passed through to MiniZinc as well, and its tail is
kept. When the child exits, the wrapper writes one side file per run, as JSON,
to the directory in BB_SIDE_DIR, named after mzn-bench's SLURM_ARRAY_TASK_ID
(which mzn-bench also sets when it runs locally):

- the peak resident set of the solver process, from wait4's ru_maxrss: exact,
  with no sampling, and counting only the solver;
- wall time, user and system CPU time, and how the child exited;
- the tail of its stderr;
- whether the memory cap in BB_MEM_CAP_MB (if set) killed it.

Signals sent to the process group reach the solver directly; the wrapper
does not forward them (see `run`). The cap is enforced by polling the child's resident set (/proc on Linux,
proc_pid_rusage on macOS), because RLIMIT_AS does not work for solvers that
reserve far more address space than they touch. A child over the cap is
killed, and the wrapper exits with status 1.

Only the standard library is used: the shim runs this file by its path.
"""

from __future__ import annotations

import collections
import ctypes
import ctypes.util
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

STDERR_TAIL_BYTES = 64 * 1024
POLL_INTERVAL_S = 0.05
MEMOUT_EXIT_STATUS = 1


def _darwin_resident_bytes():
    """A function pid -> resident bytes, using proc_pid_rusage, or None."""
    path = ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib"
    try:
        libproc = ctypes.CDLL(path, use_errno=True)
    except OSError:
        return None

    class RusageInfoV0(ctypes.Structure):
        _fields_ = [
            ("ri_uuid", ctypes.c_uint8 * 16),
            ("ri_user_time", ctypes.c_uint64),
            ("ri_system_time", ctypes.c_uint64),
            ("ri_pkg_idle_wkups", ctypes.c_uint64),
            ("ri_interrupt_wkups", ctypes.c_uint64),
            ("ri_pageins", ctypes.c_uint64),
            ("ri_wired_size", ctypes.c_uint64),
            ("ri_resident_size", ctypes.c_uint64),
            ("ri_phys_footprint", ctypes.c_uint64),
            ("ri_proc_start_abstime", ctypes.c_uint64),
            ("ri_proc_exit_abstime", ctypes.c_uint64),
        ]

    proc_pid_rusage = libproc.proc_pid_rusage
    proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(RusageInfoV0)]
    proc_pid_rusage.restype = ctypes.c_int

    def resident(pid: int) -> int | None:
        info = RusageInfoV0()
        if proc_pid_rusage(pid, 0, ctypes.byref(info)) != 0:  # 0 = RUSAGE_INFO_V0
            return None
        return int(info.ri_resident_size)

    return resident


def _linux_resident_bytes(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/status") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def resident_bytes_reader():
    """A function pid -> current resident bytes (None if unknown) for this platform."""
    if sys.platform == "darwin":
        reader = _darwin_resident_bytes()
        if reader is not None:
            return reader
    if sys.platform.startswith("linux"):
        return _linux_resident_bytes
    return lambda pid: None


def maxrss_bytes(ru_maxrss: int) -> int:
    """ru_maxrss is in bytes on macOS and in kilobytes on Linux."""
    return ru_maxrss if sys.platform == "darwin" else ru_maxrss * 1024


class StderrPump(threading.Thread):
    """Copy the child's stderr to ours as it arrives, and keep its tail."""

    def __init__(self, stream):
        super().__init__(daemon=True)
        self.stream = stream
        self.tail: collections.deque[bytes] = collections.deque()
        self.tail_size = 0

    def run(self) -> None:
        out = sys.stderr.buffer
        while chunk := self.stream.read1(65536):
            try:
                out.write(chunk)
                out.flush()
            except (BrokenPipeError, ValueError):
                pass
            self.tail.append(chunk)
            self.tail_size += len(chunk)
            while self.tail_size - len(self.tail[0]) >= STDERR_TAIL_BYTES:
                self.tail_size -= len(self.tail.popleft())

    def text(self) -> str:
        data = b"".join(self.tail)[-STDERR_TAIL_BYTES:]
        return data.decode("utf-8", errors="replace")


class MemoryWatch(threading.Thread):
    """Poll the child's resident set, and kill it above the cap."""

    def __init__(self, pid: int, cap_bytes: int | None):
        super().__init__(daemon=True)
        self.pid = pid
        self.cap_bytes = cap_bytes
        self.read = resident_bytes_reader()
        self.peak_bytes = 0
        self.memout = False
        self.done = threading.Event()

    def run(self) -> None:
        while not self.done.is_set():
            rss = self.read(self.pid)
            if rss is not None:
                self.peak_bytes = max(self.peak_bytes, rss)
                if self.cap_bytes is not None and rss > self.cap_bytes:
                    self.memout = True
                    try:
                        os.kill(self.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    return
            self.done.wait(POLL_INTERVAL_S)


def side_file_path(side_dir: Path) -> Path:
    task = os.environ.get("SLURM_ARRAY_TASK_ID", "local")
    return side_dir / f"{task}_{os.getpid()}.json"


def write_side_file(path: Path, record: dict) -> None:
    """Write atomically, so the collector never reads half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=1) + "\n")
    os.replace(tmp, path)


def run(argv: list[str]) -> int:
    if len(argv) < 1:
        print("usage: wrapper.py <solver binary> <solver arguments...>", file=sys.stderr)
        return 2
    real, args = argv[0], argv[1:]
    side_dir = os.environ.get("BB_SIDE_DIR")
    cap_mb = os.environ.get("BB_MEM_CAP_MB")
    cap_bytes = int(float(cap_mb) * 1024 * 1024) if cap_mb else None

    # MiniZinc stops a solver by signalling its whole process group (killpg,
    # SIGINT, then SIGTERM, then SIGKILL), and SLURM signals every process of
    # the job step. The solver, which stays in this process group, gets those
    # signals directly; forwarding them would deliver each twice. The wrapper
    # only has to outlive the solver to write the side file, so it catches them
    # and does nothing. A handler, unlike SIG_IGN, is not inherited across exec.
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, lambda _signum, _frame: None)

    started = time.time()
    t0 = time.perf_counter()
    child = subprocess.Popen([real, *args], stderr=subprocess.PIPE)

    pump = StderrPump(child.stderr)
    pump.start()
    watch = MemoryWatch(child.pid, cap_bytes)
    watch.start()

    # wait4 reaps the child and returns its resource usage, which Popen.wait
    # does not. An interrupted wait4 is retried after the handler runs (PEP 475).
    _, status, usage = os.wait4(child.pid, 0)
    child.returncode = os.waitstatus_to_exitcode(status)
    wall_s = time.perf_counter() - t0
    watch.done.set()
    watch.join()
    pump.join(timeout=5)

    if child.returncode < 0:
        exit_status = 128 - child.returncode
    else:
        exit_status = child.returncode
    if watch.memout:
        print(
            f"wrapper: the solver exceeded the memory cap of {cap_mb} MB and was killed",
            file=sys.stderr,
            flush=True,
        )
        exit_status = MEMOUT_EXIT_STATUS

    if side_dir:
        write_side_file(
            side_file_path(Path(side_dir)),
            {
                "task": os.environ.get("SLURM_ARRAY_TASK_ID", "local"),
                "configuration": os.environ.get("BB_CONFIG"),
                "solver": real,
                "args": args,
                "started": started,
                "wall_s": wall_s,
                "user_s": usage.ru_utime,
                "sys_s": usage.ru_stime,
                "peak_rss_bytes": maxrss_bytes(usage.ru_maxrss),
                "polled_peak_rss_bytes": watch.peak_bytes,
                "returncode": child.returncode,
                "mem_cap_mb": float(cap_mb) if cap_mb else None,
                "memout": watch.memout,
                "stderr_tail": pump.text(),
            },
        )
    return exit_status


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
