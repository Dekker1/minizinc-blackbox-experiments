"""common/task.py: the local copy of a task's files, and the copy back of its results."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from common import bench, task


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A small repository: an install, two experiments, a wrapped solver."""
    root = tmp_path / "repo"
    install = root / "software" / "install"
    for d in ["bin", "lib", "include", "share/minizinc/solvers"]:
        (install / d).mkdir(parents=True)
    (install / "bin" / "minizinc").write_bytes(b"\x7fELF binary")
    (install / "lib" / "libbb.so").write_bytes(b"\x7fELF library")
    (install / "lib" / "libbb.a").write_bytes(b"archive")
    (install / "include" / "bb.h").write_text("int bb();\n")
    # A script in bin/ that names the install by a symlinked spelling, as
    # install.sh used to (~/co33_scratch is a symlink on M3).
    (tmp_path / "link").symlink_to(root)
    (install / "bin" / "fzn-x").write_text(
        f'#!/bin/sh\nexec "{tmp_path}/link/software/install/bin/minizinc" "$@"\n'
    )
    (root / "common").mkdir()
    (root / "common" / "wrapper.py").write_text("# wrapper\n")

    # planning-scheduling's ps-lp.mzn includes lp-relaxation's lp_bb.mzn.
    for d in ["a/models", "b/models", "a/data"]:
        (root / d).mkdir(parents=True)
    (root / "a" / "models" / "m.mzn").write_text('include "../../b/models/lib.mzn";\n')
    (root / "b" / "models" / "lib.mzn").write_text('include "blackbox_libs.mzn";\n')
    (root / "b" / "models" / "blackbox_libs.mzn").write_text(
        f'string: bb_lib = "{install}/lib/libbb.so";\n'
    )
    (root / "a" / "data" / "d.dzn").write_text(f'lib = "{install}/lib/libbb.so";\nn = 3;\n')

    run = root / "a" / "results" / "run"
    (run / "solvers").mkdir(parents=True)
    shim = run / "solvers" / "c.sh"
    shim.write_text(
        f"#!/bin/sh\nBB_SIDE_DIR='{run}/side' BB_CONFIG=c exec /usr/bin/python3 "
        f"'{root}/common/wrapper.py' '{install}/bin/fzn-x' \"$@\"\n"
    )
    msc = run / "solvers" / "c.msc"
    msc.write_text(
        json.dumps({"id": "x", "executable": str(shim), "mznlib": f"{install}/share/minizinc/x"})
    )
    instances = run / "instances-submitted.csv"
    with instances.open("w", newline="") as fh:
        w = csv.writer(fh, dialect="unix")
        w.writerow(["problem", "model", "data_file"])
        w.writerow(["p1", str(root / "a" / "models" / "m.mzn"), str(root / "a" / "data" / "d.dzn")])
    configs = [
        {
            "name": n,
            "sol_ident": str(msc),
            "solver": "",
            "minizinc": None,
            "extra_model_files": [],
            "stage": None,
        }
        for n in ["c", "d"]
    ]

    monkeypatch.setattr(task, "REPO", root)
    monkeypatch.setattr(task, "INSTALL", install)
    monkeypatch.setattr(task, "WRAPPER", root / "common" / "wrapper.py")
    return {
        "root": root,
        "install": install,
        "run": run,
        "instances": instances,
        "configs": configs,
        "link": tmp_path / "link",
    }


def prepare(repo, tmp_path, task_index=1):
    stage = task.Stage(tmp_path / "stage")
    env = {
        "PATH": f"{repo['link']}/software/install/bin:/usr/bin",
        "MZN_SOLVER_PATH": f"{repo['install']}/share/minizinc/solvers",
    }
    return stage, stage.prepare(repo["instances"], repo["configs"], task_index, repo["run"], env)


def test_selects_the_row_and_configuration_as_mzn_bench_does(repo):
    assert task.select(repo["instances"], repo["configs"], 1)[:2] == (1, repo["configs"][0])
    assert task.select(repo["instances"], repo["configs"], 2)[:2] == (1, repo["configs"][1])
    with pytest.raises(IndexError):
        task.select(repo["instances"], repo["configs"], 3)


def test_stages_only_where_asked():
    assert task.wants_stage({"SLURM_JOB_ID": "1", "TMPDIR": "/tmp"})
    assert not task.wants_stage({"SLURM_JOB_ID": "1"})
    assert not task.wants_stage({"TMPDIR": "/tmp"})
    assert task.wants_stage({"BB_STAGE": "1"})
    assert not task.wants_stage({"BB_STAGE": "0", "SLURM_JOB_ID": "1", "TMPDIR": "/tmp"})


def test_the_run_reads_only_the_local_copy(repo, tmp_path):
    stage, (instances, configs, out, env) = prepare(repo, tmp_path)
    root = stage.root
    local_install = stage.local(repo["install"].resolve())

    def local(p: Path) -> Path:
        return stage.local(p.resolve())

    # The install, without what a run does not read.
    assert (local_install / "lib" / "libbb.so").exists()
    assert not (local_install / "lib" / "libbb.a").exists()
    assert not (local_install / "include").exists()
    assert f'exec "{local_install}/bin/minizinc"' in (local_install / "bin" / "fzn-x").read_text()

    # The configuration names the local solver config, which names the local
    # shim, which runs the local wrapper and solver and writes side files locally.
    config = configs[0]
    msc = Path(config["sol_ident"])
    assert msc == local(repo["run"] / "solvers" / "c.msc")
    solver = json.loads(msc.read_text())
    assert solver["executable"] == str(local(repo["run"] / "solvers" / "c.sh"))
    assert solver["mznlib"] == f"{local_install}/share/minizinc/x"
    shim = Path(solver["executable"]).read_text()
    assert f"'{local(repo['root'] / 'common' / 'wrapper.py')}'" in shim
    assert f"'{local_install}/bin/fzn-x'" in shim
    assert f"BB_SIDE_DIR='{out}/side'" in shim
    assert "/usr/bin/python3" in shim
    assert config["minizinc"] == str(local_install / "bin" / "minizinc")
    assert config["stage"] is False

    # The instance list names the local model and data; the include across
    # experiments resolves in the copy, and the blackbox library is the local one.
    _, _, (_, model, data) = task.select(instances, configs, 1)
    assert Path(model) == local(repo["root"] / "a" / "models" / "m.mzn")
    assert (Path(model).parent / "../../b/models/lib.mzn").exists()
    libs = Path(model).parent / "../../b/models/blackbox_libs.mzn"
    assert f'"{local_install}/lib/libbb.so"' in libs.read_text()
    assert f'"{local_install}/lib/libbb.so"' in Path(data).read_text()

    # Paths in the environment, by either spelling, and nothing else.
    assert env["PATH"] == f"{local_install}/bin:/usr/bin"
    assert env["MZN_SOLVER_PATH"] == f"{local_install}/share/minizinc/solvers"

    # Everything is under the stage, and the originals are untouched.
    assert str(root) in str(msc) and out.is_relative_to(root)
    assert str(repo["install"]) in (repo["run"] / "solvers" / "c.sh").read_text()


def test_a_path_left_on_shared_storage_is_found(repo, tmp_path):
    stage = task.Stage(tmp_path / "stage")
    text = f'x = "{repo["link"]}/software/install/lib/libbb.so"; y = "/usr/lib/libc.so"'
    assert stage.shared_install_paths(text) == [f"{repo['link']}/software/install/lib/libbb.so"]


def test_results_are_copied_back_with_the_original_paths(repo, tmp_path):
    stage, (instances, configs, out, _) = prepare(repo, tmp_path)
    _, _, (_, model, _) = task.select(instances, configs, 1)
    (out / "1_c_stats.yml").write_text(f"{{model: {model}, status: OPTIMAL_SOLUTION}}\n")
    (out / "side").mkdir()
    (out / "side" / "1.json").write_text('{"peak_rss_mb": 3}\n')
    stage.copy_back()

    stats = (repo["run"] / "1_c_stats.yml").read_text()
    assert f"model: {(repo['root'] / 'a' / 'models' / 'm.mzn').resolve()}," in stats
    assert str(stage.root) not in stats
    assert (repo["run"] / "side" / "1.json").read_text() == '{"peak_rss_mb": 3}\n'
    assert not list(repo["run"].rglob("*.tmp"))


def test_sbatch_runs_the_task_script_and_keeps_its_output(tmp_path):
    from datetime import timedelta

    cmd = bench.sbatch_command(
        tmp_path / "i.csv", tmp_path, "j", 4, 2048, timedelta(seconds=60), None, ["fitc"]
    )
    # sbatch runs a script from a copy in its spool directory, so the task
    # script goes through --wrap with its own path.
    wrap = cmd[-1]
    assert wrap.startswith("--wrap=exec ")
    assert wrap.endswith(f"{task.Path(task.__file__).resolve()} {tmp_path / 'i.csv'} {tmp_path}")
    assert f"--output={tmp_path}/task-logs/%a.log" in cmd
    assert "--cpus-per-task=1" in cmd and "--partition=fitc" in cmd
