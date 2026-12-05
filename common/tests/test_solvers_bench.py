"""Pinned and wrapped solver configs, instance staging and the run record."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from common import bench, solvers


def test_pinned_solvers_load_from_software_install():
    for solver_id in solvers.EFFORT_STATISTIC:
        config = solvers.pinned_config(solver_id)
        assert config.parent == solvers.SOLVER_CONFIGS
        assert solvers.solver(solver_id).id == solver_id


def test_unknown_solver_is_an_error():
    with pytest.raises(LookupError, match="run software/install.sh"):
        solvers.pinned_config("org.example.none")


def test_wrapped_config_points_at_a_shim(tmp_path):
    s = solvers.wrapped_solver(solvers.GECODE, "gecode-x", tmp_path, mem_cap_mb=512)
    msc = tmp_path / "solvers" / "gecode-x.msc"
    config = json.loads(msc.read_text())
    assert s.id == solvers.GECODE
    shim = Path(config["executable"])
    assert shim == tmp_path.resolve() / "solvers" / "gecode-x.sh"
    assert os.access(shim, os.X_OK)
    text = shim.read_text()
    assert "BB_MEM_CAP_MB=512" in text and "BB_CONFIG=gecode-x" in text
    assert str(solvers.WRAPPER) in text and "fzn-gecode" in text
    assert Path(config["mznlib"]).is_absolute() and Path(config["mznlib"]).is_dir()


def test_stage_instances_makes_paths_absolute(tmp_path):
    base = tmp_path / "exp"
    (base / "models").mkdir(parents=True)
    (base / "models" / "m.mzn").write_text("")
    (base / "models" / "d.dzn").write_text("")
    listing = tmp_path / "list.csv"
    listing.write_text("problem,model,data_file\np,models/m.mzn,models/d.dzn\n")
    staged = bench.stage_instances(listing, tmp_path / "out", base)
    line = staged.read_text().splitlines()[1]
    assert line == f'"p","{base.resolve()}/models/m.mzn","{base.resolve()}/models/d.dzn"'

    listing.write_text("problem,model,data_file\np,models/missing.mzn,\n")
    with pytest.raises(SystemExit, match="does not exist"):
        bench.stage_instances(listing, tmp_path / "out", base)


def test_stage_instances_takes_several_model_files(tmp_path):
    # mzn-bench splits the model column on ':' like the data column; each file
    # must exist.
    base = tmp_path / "exp"
    base.mkdir()
    for f in ("a.mzn", "b.mzn"):
        (base / f).write_text("")
    listing = tmp_path / "list.csv"
    listing.write_text("problem,model,data_file\np,a.mzn:b.mzn,\n")
    staged = bench.stage_instances(listing, tmp_path / "out", base)
    model = staged.read_text().splitlines()[1].split(",")[1]
    assert model == f'"{base.resolve()}/a.mzn:{base.resolve()}/b.mzn"'

    listing.write_text("problem,model,data_file\np,a.mzn:c.mzn,\n")
    with pytest.raises(SystemExit, match=r"c\.mzn does not exist"):
        bench.stage_instances(listing, tmp_path / "out", base)


def test_run_record_refuses_a_different_run_set(tmp_path):
    record = {
        "configurations": ["a", "b"],
        "timeout_s": 10.0,
        "mem_cap_mb": None,
        "instances": "/x.csv",
    }
    bench.write_run_record(tmp_path, record)
    bench.write_run_record(tmp_path, record)  # the same run set, resumed
    with pytest.raises(SystemExit, match="different run set"):
        bench.write_run_record(tmp_path, {**record, "configurations": ["b", "a"]})


def test_slurm_needs_a_target(monkeypatch):
    monkeypatch.setattr(bench, "SLURM_PARTITION", None)
    monkeypatch.setattr(bench, "SLURM_NODELIST", None)
    assert bench.slurm_target(False) == (None, None)
    with pytest.raises(SystemExit, match="BB_SLURM_PARTITION"):
        bench.slurm_target(True)
    monkeypatch.setattr(bench, "SLURM_PARTITION", "p1,p2")
    assert bench.slurm_target(True) == (None, ["p1", "p2"])
