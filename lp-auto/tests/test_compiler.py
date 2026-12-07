"""The automatic LP relaxation in the compiler: triggers, links, CP model, propagator.

Every test compiles with the pinned compiler (software/install). MINIZINC overrides it, for
testing another build of the same source (a mutant, say).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "challenge"))

import corpus
import inventory

MINIZINC = Path(os.environ.get("MINIZINC", ROOT / "software" / "install" / "bin" / "minizinc"))
STDLIB = ROOT / "software" / "install" / "share" / "minizinc"
CONFIGS = STDLIB / "solvers"
SOLVERS = ["chuffed", "gecode", "huub", "cp-sat"]
MODELS = HERE / "models"
LP_RELAXATION = ROOT / "lp-relaxation"
SMALL = LP_RELAXATION / "instances" / "small"
STAT = re.compile(r"^%%%mzn-stat: (\w+)=(.*)$", re.MULTILINE)


def minizinc(solver: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    cmd = [str(MINIZINC), "--stdlib-dir", str(STDLIB), "--solver", str(CONFIGS / f"{solver}.msc")]
    return subprocess.run([*cmd, *args], capture_output=True, text=True, check=check, cwd=ROOT)


def compile_(solver: str, files: list[Path], *flags: str, tmp: Path) -> tuple:
    """(FlatZinc signature, lpRelax* statistics, stderr) of one compilation."""
    fzn = tmp / f"{solver}-{len(list(tmp.iterdir()))}.fzn"
    ozn = fzn.with_suffix(".ozn")
    proc = minizinc(
        solver, "-c", "-s", "--fzn", str(fzn), "--ozn", str(ozn), *flags, *map(str, files)
    )
    stats = {k: v.strip('"') for k, v in STAT.findall(proc.stdout + proc.stderr)}
    return inventory.fzn_signature(fzn), stats, proc.stderr


def solve(solver: str, files: list[Path], *flags: str) -> dict:
    """The statistics of a complete solve, as strings."""
    proc = minizinc(solver, "-s", "--time-limit", "60000", *flags, *map(str, files))
    assert "==========" in proc.stdout or "=====UNSAT" in proc.stdout, proc.stdout[-500:]
    return dict(STAT.findall(proc.stdout + proc.stderr))


# Each model holds one linking case (see its header). The expected (links, skipped links): a
# link to every top-level integer and Boolean variable that the plain CP model keeps, and a
# skip for every other.
LINK_CASES = {
    "alias": (16, 0),
    "output_only": (6, 0),
    "search_only": (6, 0),
    "deferred_bool": (4, 2),
    "dead_chain": (2, 2),
}


@pytest.mark.parametrize("solver", SOLVERS)
@pytest.mark.parametrize("model", sorted(LINK_CASES))
def test_link_cases(solver, model, tmp_path):
    files = [MODELS / f"{model}.mzn"]
    plain, plain_stats, _ = compile_(solver, files, tmp=tmp_path)
    lp, stats, _ = compile_(solver, files, "--lp-relax", tmp=tmp_path)
    assert "lpRelaxStatus" not in plain_stats
    assert stats["lpRelaxStatus"] == "added"
    assert (int(stats["lpRelaxLinks"]), int(stats["lpRelaxUnusedLinks"])) == LINK_CASES[model]
    assert inventory.structure_diff(plain, lp) == {}


@pytest.mark.parametrize("solver", ["chuffed", "gecode"])
def test_unused_links_are_skipped(solver, tmp_path):
    """smelt: links to variables that the plain compilation drops are skipped; linking them
    (link-unused) would change the CP model."""
    if not corpus.CORPUS.exists():
        pytest.skip("the challenge corpus is not fetched (corpus.py)")
    files = [corpus.CORPUS / "2014/smelt/smelt.mzn", corpus.CORPUS / "2014/smelt/smelt_2.dzn"]
    plain, _, _ = compile_(solver, files, tmp=tmp_path)
    lp, stats, _ = compile_(solver, files, "--lp-relax", tmp=tmp_path)
    assert int(stats["lpRelaxUnusedLinks"]) > 0
    assert inventory.structure_diff(plain, lp) == {}
    every, _, _ = compile_(
        solver, files, "--lp-relax", "--lp-relax-options", "link-unused", tmp=tmp_path
    )
    assert inventory.structure_diff(plain, every) != {}


def test_triggers(tmp_path):
    model = MODELS / "alias.mzn"
    annotated = tmp_path / "annotated.mzn"
    annotated.write_text(
        model.read_text().replace("solve ::", 'solve :: lp_relax("default=exclude") ::', 1)
    )

    def stats(*args):
        return compile_("gecode", *args, tmp=tmp_path)[1]

    assert "lpRelaxStatus" not in stats([model])
    assert stats([model], "--lp-relax")["lpRelaxStatus"] == "added"
    assert "lpRelaxStatus" not in stats([model], "--lp-relax", "--no-lp-relax")
    # The annotation enables it. With default=exclude and no lp_include, no constraint makes a
    # row (the objective is a variable, defined by an excluded constraint).
    assert stats([annotated])["lpRelaxRows"] == "0"
    assert "lpRelaxStatus" not in stats([annotated], "--no-lp-relax")
    # Command-line options override the annotation's
    assert int(stats([annotated], "--lp-relax-options", "default=include")["lpRelaxRows"]) > 1


def test_bad_option_is_an_error():
    proc = minizinc(
        "gecode",
        "-c",
        "--lp-relax",
        "--lp-relax-options",
        "default=maybe",
        str(MODELS / "alias.mzn"),
        check=False,
    )
    assert proc.returncode != 0
    assert "unknown option" in proc.stderr


# The relaxation library: its source, which the install copies to share/minizinc/lp_relax (the
# library of option relax). The tests name the source directory, so that they test it before
# it is installed.
RELAX_LIBRARY = ROOT / "software" / "minizinc" / "share" / "minizinc" / "lp_relax"
RELAX = f"relax-library={RELAX_LIBRARY}"


@pytest.mark.parametrize("solver", ["chuffed", "gecode"])
@pytest.mark.parametrize("kind", ["cumulative", "optional", "disjunctive"])
def test_relax_keeps_every_solution(solver, kind):
    """The energy rows cut off no solution: every solution, counted with and without the LP.
    The model's windows make some rows tight, so a row that is too strong loses solutions."""

    def count(*flags):
        model = str(MODELS / "energy.mzn")
        proc = minizinc(solver, "-a", "-s", "-D", f'kind="{kind}"', *flags, model)
        if flags:
            assert '%%%mzn-stat: lpRelaxStatus="added"' in proc.stdout
        return proc.stdout.count("----------")

    plain = count()
    assert plain > 0
    assert count("--lp-relax", "--lp-relax-options", RELAX) == plain


@pytest.mark.parametrize("solver", SOLVERS)
def test_relax_leaves_the_cp_model(solver, tmp_path):
    """The library changes only the side compilation: the CP model is the plain one."""
    files = [MODELS / "energy.mzn"]
    flags = ["-D", 'kind="cumulative"']
    plain, _, _ = compile_(solver, files, *flags, tmp=tmp_path)
    lp, stats, _ = compile_(
        solver, files, *flags, "--lp-relax", "--lp-relax-options", RELAX, tmp=tmp_path
    )
    assert stats["lpRelaxStatus"] == "added"
    assert inventory.structure_diff(plain, lp) == {}


def test_relax_options(tmp_path):
    files = [MODELS / "energy.mzn"]
    flags = ["-D", 'kind="cumulative"', "--lp-relax", "--lp-relax-options"]
    proc = minizinc("gecode", "-c", *flags, f"relax-library={tmp_path / 'none'}", *map(str, files),
                    check=False)  # fmt: skip
    assert proc.returncode != 0
    assert "no relaxation library" in proc.stderr
    if not (STDLIB / "lp_relax").is_dir():
        pytest.skip("the relaxation library is not installed yet")
    installed = compile_("gecode", files, *flags, "relax", tmp=tmp_path)[1]
    source = compile_("gecode", files, *flags, RELAX, tmp=tmp_path)[1]
    assert installed["lpRelaxRows"] == source["lpRelaxRows"]


# The hand-written LP of lp-relaxation against the automatic one restricted to the same
# constraints (default=exclude and the models' lp_include): the same propagator on the same
# LP, so the same search, node for node.
HAND = {
    "gap1-1": (["gap-max.mzn", "gap-lp.mzn"], "gap-max.mzn", "default=exclude"),
    "gap5-2": (["gap-max.mzn", "gap-lp.mzn"], "gap-max.mzn", "default=exclude"),
    "mknap1-03": (["mkp.mzn", "mkp-lp.mzn"], "mkp.mzn", "default=exclude,warm"),
    "pb5": (["mkp.mzn", "mkp-lp.mzn"], "mkp.mzn", "default=exclude,warm"),
}


@pytest.mark.parametrize("solver", ["chuffed", "gecode"])
@pytest.mark.parametrize("instance", sorted(HAND))
def test_matches_hand_written_lp(solver, instance):
    hand_models, auto_model, options = HAND[instance]
    data = SMALL / f"{instance}.dzn"
    hand = solve(solver, [*(LP_RELAXATION / "models" / m for m in hand_models), data])
    auto = solve(
        solver,
        [HERE.parent / "models" / auto_model, data],
        "--lp-relax",
        "--lp-relax-options",
        options,
    )
    assert auto["lpRelaxStatus"] == '"added"'
    for key in ("nodes", "failures", "objective"):
        if key in hand:
            assert auto[key] == hand[key], key


# An unmodified compiler binary inside its own install prefix
REFERENCE = os.environ.get("MZN_REFERENCE")


@pytest.mark.skipif(REFERENCE is None, reason="MZN_REFERENCE (an unmodified compiler) not set")
@pytest.mark.parametrize("solver", SOLVERS)
@pytest.mark.parametrize("model", sorted(LINK_CASES))
def test_flag_off_identity(solver, model, tmp_path):
    """Without --lp-relax the compiler writes what the unmodified one does."""
    files = [str(MODELS / f"{model}.mzn")]
    out = {}
    old = Path(REFERENCE)
    for name, binary, configs in (
        ("new", MINIZINC, CONFIGS),
        ("old", old, old.parents[1] / "share" / "minizinc" / "solvers"),
    ):
        fzn, ozn = tmp_path / f"{name}.fzn", tmp_path / f"{name}.ozn"
        subprocess.run(
            [str(binary), "--solver", str(configs / f"{solver}.msc"), "-c"]
            + ["--fzn", str(fzn), "--ozn", str(ozn), *files],
            check=True,
            capture_output=True,
        )
        out[name] = [
            [line for line in p.read_text().splitlines() if not line.startswith("%")]
            for p in (fzn, ozn)
        ]
    assert out["new"] == out["old"]
