"""The model-family harness: bench.py's rows and keys, and analysis.py's parsing."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str):
    """lp-auto's bench.py or analysis.py, by path: the challenge harness has modules of the
    same names (test_harness.py)."""
    spec = importlib.util.spec_from_file_location(f"lp_auto_{name}", HERE.parent / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bench = _load("bench")
analysis = _load("analysis")

# Instances whose files ship with the repository (lp-relaxation's small/ and a
# planning-scheduling name; row() needs only the paths, not the files).
INSTANCES = {
    "lp-relaxation": [
        {"name": "mknap1-03", "problem": "mkp", "maximise": True},
        {"name": "gap1-1", "problem": "gap", "maximise": True},
        {"name": "gapa-1", "problem": "gap", "maximise": False},
    ],
    "planning-scheduling": ["c24j3m1"],
}


@pytest.mark.parametrize("family", sorted(INSTANCES))
@pytest.mark.parametrize("setting", bench.SETTINGS)
@pytest.mark.parametrize("key", list(bench.KEYS))
def test_key_round_trip(family, setting, key):
    for inst in INSTANCES[family]:
        _, model, data = bench.row(family, inst, key, setting)
        config = bench.configuration_name(setting, key)
        assert bench.key_of(family, config, model, data) == key


@pytest.mark.parametrize("setting", ["gecode", "chuffed"])
def test_plain_rows_are_the_source_experiments(setting):
    """plain, rootcut and hand are the source experiment's own rows, so they can be imported."""
    for family, insts in INSTANCES.items():
        source = bench.FAMILIES[family]
        for inst in insts:
            for key in bench.PLAIN_KEYS:
                _, model, data = bench.row(family, inst, key, setting)
                assert source.model_key(model, data) == bench.KEYS[key].source[family]


def test_auto_rows_use_the_copy_with_the_plain_data():
    for family, insts in INSTANCES.items():
        for inst in insts:
            _, plain_model, plain_data = bench.row(family, inst, "plain", "gecode")
            _, model, data = bench.row(family, inst, "auto", "gecode")
            assert Path(model).parent == bench.MODELS_DIR
            assert Path(model).name == Path(plain_model).name
            assert data == plain_data


def test_auto_keys_differ_only_in_flags():
    assert {k: bench.KEYS[k].flags for k in bench.AUTO_KEYS} == {
        "auto": {"lp-relax": True},
        "autoadapt": {"lp-relax": True, "lp-relax-options": "adapt"},
        "matched": {"lp-relax": True, "lp-relax-options": "default=exclude"},
        "relax": {"lp-relax": True, "lp-relax-options": "relax"},
        "relaxadapt": {"lp-relax": True, "lp-relax-options": "relax,adapt"},
    }


def test_final_grid_is_within_the_source_final_grids():
    """--final runs instances and settings whose rootcut and hand-written LP runs exist."""
    lp, ps = bench.lp_bench, bench.ps_bench
    final_lp = {q["name"] for q in lp.grid_instances()[0] if lp.in_final(q)}
    assert set(bench.FINAL_INSTANCES["lp-relaxation"]) <= final_lp
    assert set(bench.FINAL_INSTANCES["planning-scheduling"]) <= set(ps.select(ps.DEFAULT_SETS))
    for setting in bench.FINAL_SETTINGS:
        assert set(ps.FINAL_MODELS[setting]) == {"rootcut", "lp"}
        for keys in lp.FINAL_MODELS[setting].values():
            assert set(keys) == {"rootcut", "lp"}
    for keys in bench.FINAL_KEYS.values():
        assert set(keys) <= set(bench.KEYS)
        assert "matched" in keys


def test_imported_keys():
    """The source experiments' final-grid models map to rootcut, handcut and hand."""
    lp, ps = bench.lp_bench, bench.ps_bench
    q = INSTANCES["lp-relaxation"][0]
    dzn = lp.published.path_of(q["name"])
    for source, key in {"rootcut": "rootcut", "lp": "handcut", "lp-noroot": "hand"}.items():
        model, data = lp.model_files(q, source), lp.data_files(dzn, source)
        assert analysis.imported_key("lp-relaxation", "gecode", model, data) == key
    name = INSTANCES["planning-scheduling"][0]
    dzn, cut = ps.hooker.path_of(name), ps.hooker.rootcut_path_of(name)
    for source, key in {"rootcut": "rootcut", "lp": "hand"}.items():
        model, data = ps.model_files(source), ps.data_files(dzn, cut, source, "gecode")
        assert analysis.imported_key("planning-scheduling", "gecode", model, data) == key


def test_summary_auto_column():
    """summary.tex's auto is the final grid's automatic key, else auto."""
    solved = analysis.pd.DataFrame(
        [
            {"group": "gap", "setting": "gecode", "instances": 3, "auto": 1, "autoadapt": 2},
            {"group": "ps", "setting": "gecode", "instances": 3, "auto": 1, "relaxadapt": 3},
            {"group": "cb", "setting": "gecode", "instances": 3, "auto": 1},
        ]
    )
    assert list(analysis.summary_frame(solved)["auto"]) == [2, 3, 1]


def test_parse_stats_reads_either_library():
    hand = "WARNING: x\nlp_bb calls=3 lp_solves=2 iterations=10 lp_s=0.5 call_s=0.6\n"
    auto = "lp_relax calls=4 lp_solves=4 iterations=12 adapt_skips=0 lp_s=0.1 call_s=0.2\n"
    assert analysis.parse_stats(hand) == {
        "lp_calls": 3,
        "lp_solves": 2,
        "lp_iterations": 10,
        "lp_s": 0.5,
        "lp_call_s": 0.6,
    }
    assert analysis.parse_stats(auto)["lp_adapt_skips"] == 0
    assert analysis.parse_stats(auto)["lp_call_s"] == 0.2
    assert analysis.parse_stats("no counters") == {}


def test_groups():
    assert analysis.group_of("lp-relaxation", "cb3-07") == "cb"
    assert analysis.group_of("lp-relaxation", "mknap2-12") == "mknap"
    assert analysis.group_of("lp-relaxation", "gap12-1") == "gap"
    assert analysis.group_of("lp-relaxation", "gapd-3") == "gapad"
    assert analysis.group_of("planning-scheduling", "e35j7m1") == "ps"
