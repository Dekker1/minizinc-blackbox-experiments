#!/usr/bin/env python3
"""Run one mzn-bench task, from a copy on the node's local disk under SLURM.

    task.py <instances.csv> <results directory>

SLURM array tasks and `bench.run_local_parallel` start this script in place
of mzn-bench's own task script (mzn_slurm.py). It reads the same environment
(MZN_SLURM_CONFIGS, MZN_SLURM_TIMEOUT, SLURM_ARRAY_TASK_ID) and calls
mzn-bench's task function for the run itself.

Under SLURM, with TMPDIR set (or with BB_STAGE=1), it first copies to TMPDIR
everything that the timed run reads: the pinned software in software/install,
the task's solver config and its shim, the solver wrapper, the task's model
and data files, and the .mzn files of every experiment's models/ directory
(a model can include another experiment's model, as planning-scheduling's
ps-lp.mzn includes lp-relaxation's lp_bb.mzn). Every path to one of these
files in the copied text files (solver configs, shims, scripts in bin/,
blackbox_libs.mzn, data files), in the configuration, in the instance list
and in PATH, LD_LIBRARY_PATH and MZN_SOLVER_PATH is changed to the copy. The
results and the wrapper's side files are written to TMPDIR too, and copied
to the results directory when the run ends.

mzn-bench's own staging (mzn-bench 7b34485) is switched off: it copies only
the .mzn files in the model's own directory, so an include from another
directory fails, and the solver, its libraries and the blackboxes still load
from shared storage.

Not copied: the Python interpreter that runs the wrapper, and blackboxes that
run as programs of their own from shared storage (windfarm's). The binaries
in the copy load their libraries from the copy only if their run path is
relative ($ORIGIN, see software/install.sh); the check below refuses a task
whose copied text files still name software/install on shared storage.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shlex
import shutil
import signal
import sys
import tempfile
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

INSTALL = REPO / "software" / "install"
WRAPPER = REPO / "common" / "wrapper.py"

# What a solver run does not read: headers, CMake and pkg-config files, static
# libraries. The rest of software/install is about 300 MB.
INSTALL_IGNORE = shutil.ignore_patterns("include", "cmake", "pkgconfig", "*.a", "*.la")

# Environment variables that hold lists of paths.
PATH_VARIABLES = ("PATH", "LD_LIBRARY_PATH", "MZN_SOLVER_PATH")

# An absolute path in a text file: starts with "/" that does not follow a word
# character, and ends at white space, a backslash, a quote, a separator or a
# bracket. The backslash ends a path inside a JSON string in a JSON string.
ABSOLUTE_PATH = re.compile(r"(?<![\w.~/])/[^\s\\\"'`:;,=()\[\]{}<>]+")

# Text files larger than this are copied as they are.
MAX_TEXT_BYTES = 16 * 1024 * 1024


def wants_stage(env: dict[str, str]) -> bool:
    """Whether to run from a local copy: BB_STAGE=1/0 decides, else SLURM with TMPDIR."""
    if env.get("BB_STAGE") in ("0", "1"):
        return env["BB_STAGE"] == "1"
    return "SLURM_JOB_ID" in env and bool(env.get("TMPDIR"))


def select(instances: Path, configs: list[dict], task: int) -> tuple[int, dict, list[str]]:
    """The (row number, configuration, CSV row) of a 1-based task index, as mzn-bench picks them."""
    row, c = divmod(task - 1, len(configs))
    with instances.open(newline="") as fh:
        reader = csv.reader(fh, dialect="unix")
        next(reader)
        for i, fields in enumerate(reader):
            if i == row:
                return row + 1, configs[c], fields
    raise IndexError(f"task {task} is past the end of {instances}")


def _is_text(path: Path) -> bool:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_TEXT_BYTES:
        return False
    with path.open("rb") as fh:
        head = fh.read(8192)
    return b"\0" not in head and not head.startswith(b"\x7fELF")


class Stage:
    """A copy of a task's files under `root`, and the map from the originals to it.

    A file or directory is copied to root/files/<its absolute path>, so that
    relative includes between copied models still resolve. A directory the run
    writes to is mapped to root/out/<n> and copied back by `copy_back`.
    """

    def __init__(self, root: Path):
        self.root = root
        self.map: dict[Path, Path] = {}
        self.outputs: list[tuple[Path, Path]] = []
        self.text: list[Path] = []

    def local(self, src: Path) -> Path:
        return self.root / "files" / src.relative_to(src.anchor)

    def copy_tree(self, src: Path, ignore=None) -> Path:
        src = src.resolve()
        dst = self.local(src)
        shutil.copytree(src, dst, symlinks=True, ignore=ignore, dirs_exist_ok=True)
        self.map[src] = dst
        return dst

    def copy_file(self, src: Path, text: bool = True) -> Path:
        src = src.resolve()
        dst = self.local(src)
        if src not in self.map:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            self.map[src] = dst
            if text and _is_text(dst):
                self.text.append(dst)
        return dst

    def output(self, src: Path) -> Path:
        """A directory the run writes to: mapped to a local one, copied back later."""
        src = src.resolve()
        if self.translate(str(src)) is not None:
            return Path(self.translate(str(src)))
        dst = self.root / "out" / str(len(self.outputs))
        dst.mkdir(parents=True)
        self.map[src] = dst
        self.outputs.append((dst, src))
        return dst

    def translate(self, path: str) -> str | None:
        """The local copy of an absolute path, or None if it is not copied."""
        if not path.startswith("/"):
            return None
        real = Path(os.path.realpath(path))
        # The deepest match wins: a copied file inside an output directory is the copy.
        for src in sorted(self.map, key=lambda p: len(p.parts), reverse=True):
            if real == src or src in real.parents:
                return str(self.map[src] / real.relative_to(src))
        return None

    def rewrite(self, text: str) -> str:
        return ABSOLUTE_PATH.sub(lambda m: self.translate(m.group()) or m.group(), text)

    def rewrite_files(self) -> None:
        for path in self.text:
            try:
                old = path.read_text()
            except UnicodeDecodeError:
                continue
            new = self.rewrite(old)
            if new != old:
                path.write_text(new)

    def shared_install_paths(self, text: str) -> list[str]:
        """The paths in `text` into software/install on shared storage."""
        install = INSTALL.resolve()
        return [
            p
            for p in ABSOLUTE_PATH.findall(text)
            if (r := Path(os.path.realpath(p))) == install or install in r.parents
        ]

    def copy_back(self) -> None:
        """Copy what the run wrote to the results directories, with the original paths."""
        back = sorted(
            ((str(dst), str(src)) for src, dst in self.map.items()),
            key=lambda d: len(d[0]),
            reverse=True,
        )
        for dst_dir, src_dir in self.outputs:
            for f in sorted(dst_dir.rglob("*")):
                if not f.is_file():
                    continue
                target = src_dir / f.relative_to(dst_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".tmp")
                if _is_text(f):
                    text = f.read_text(errors="surrogateescape")
                    for local, original in back:
                        text = text.replace(local, original)
                    tmp.write_text(text, errors="surrogateescape")
                else:
                    shutil.copyfile(f, tmp)
                tmp.replace(target)

    def prepare(
        self, instances: Path, configs: list[dict], task: int, out_dir: Path, env: dict[str, str]
    ) -> tuple[Path, list[dict], Path, dict[str, str]]:
        """Copy the task's files. Return the local instance list, configurations,
        results directory and the changed environment variables."""
        _, config, fields = select(instances, configs, task)

        self.copy_tree(INSTALL, ignore=INSTALL_IGNORE)
        install = self.map[INSTALL.resolve()]
        for f in (install / "bin").iterdir():
            if _is_text(f):
                self.text.append(f)
        local_out = self.output(out_dir)

        # The solver config, and the shim and wrapper it runs.
        ident = config.get("sol_ident")
        if ident and Path(ident).is_absolute() and Path(ident).exists():
            msc = Path(ident)
            self.copy_file(msc)
            exe = json.loads(msc.read_text()).get("executable", "")
            if exe and Path(exe).is_absolute() and Path(exe).exists():
                shim = Path(exe).resolve()
                if INSTALL.resolve() not in shim.parents:
                    self.copy_file(shim)
                    side = re.search(r"BB_SIDE_DIR=(\S+)", shim.read_text())
                    if side:
                        self.output(Path(shlex.split(side.group(1))[0]))
                    if WRAPPER.name in shim.read_text():
                        self.copy_file(WRAPPER)

        # The model and data files, and every .mzn file a model can include.
        model_files = [Path(f) for f in fields[1].split(":") if f]
        model_files += [Path(f) for f in config.get("extra_model_files") or []]
        dirs = {f.resolve().parent for f in model_files if f.is_absolute()}
        dirs |= {d.resolve() for d in REPO.glob("*/models") if d.is_dir()}
        for d in sorted(dirs):
            for f in d.rglob("*.mzn"):
                self.copy_file(f)
        for f in model_files:
            if f.is_absolute():
                self.copy_file(f)
        for f in fields[2].split(":"):
            if f and Path(f).is_absolute():
                self.copy_file(Path(f))

        self.rewrite_files()

        local_instances = self.root / "instances.csv"
        local_instances.write_text(self.rewrite(instances.read_text()))
        local_configs = json.loads(self.rewrite(json.dumps(configs)))
        for c in local_configs:
            c["stage"] = False
            if not c.get("minizinc"):
                c["minizinc"] = str(install / "bin" / "minizinc")
        changed = {
            k: ":".join(self.translate(p) or p for p in env[k].split(":"))
            for k in PATH_VARIABLES
            if env.get(k)
        }

        # Refuse to run if anything the run reads still names the shared copy.
        _, local_config, local_fields = select(local_instances, local_configs, task)
        checked = [json.dumps(local_config), ",".join(local_fields), *changed.values()]
        checked += [p.read_text(errors="replace") for p in self.text]
        left = sorted({p for t in checked for p in self.shared_install_paths(t)})
        if left:
            raise RuntimeError(
                f"the local copy still names software/install on shared storage: {left[:5]}"
            )
        return local_instances, local_configs, local_out, changed


def main(instances: Path, out_dir: Path) -> None:
    from mzn_bench import mzn_slurm

    configs = json.loads(os.environ["MZN_SLURM_CONFIGS"])
    for c in configs:
        c["stage"] = False
    if not wants_stage(dict(os.environ)):
        os.environ["MZN_SLURM_CONFIGS"] = json.dumps(configs)
        mzn_slurm.main(instances, out_dir)
        return

    task = int(os.environ["SLURM_ARRAY_TASK_ID"])
    stage = Stage(Path(tempfile.mkdtemp(prefix="bb_stage_")))
    try:
        try:
            local_instances, local_configs, local_out, env = stage.prepare(
                instances, configs, task, out_dir, dict(os.environ)
            )
        except Exception:  # noqa: BLE001 (any failure of the copy is the task's error file)
            row, config, _ = select(instances, configs, task)
            (out_dir / f"{row}_{config['name']}_err.txt").write_text(
                f"ERROR: the local copy failed\n{traceback.format_exc()}"
            )
            return
        os.environ.update(env)
        os.environ["MZN_SLURM_CONFIGS"] = json.dumps(local_configs)
        mzn_slurm.main(local_instances, local_out)
    finally:
        # mzn-bench has handled the time limit's SIGTERM by now: finish the copy.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            stage.copy_back()
        finally:
            shutil.rmtree(stage.root, ignore_errors=True)


if __name__ == "__main__":
    from mzn_bench import mzn_slurm

    signal.signal(signal.SIGTERM, mzn_slurm._terminate)  # as mzn_slurm.py does
    main(Path(sys.argv[1]), Path(sys.argv[2]))
