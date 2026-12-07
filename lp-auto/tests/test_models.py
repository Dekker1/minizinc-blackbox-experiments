"""The annotated model copies in lp-auto/models against their originals.

Without --lp-relax a copy must compile to the FlatZinc and output model of its
original, so that the plain runs of either are the same runs. With it, every
solver must prove the optimum that the plain original proves.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from test_compiler import CONFIGS, MINIZINC, ROOT, SMALL, SOLVERS, STDLIB

MODELS = ROOT / "lp-auto" / "models"
DATA = ROOT / "lp-auto" / "tests" / "data"
LP_MODELS = ROOT / "lp-relaxation" / "models"
PS_MODELS = ROOT / "planning-scheduling" / "models"

# name: (annotated copy, original, data, -D assignments)
CASES = {
    "mkp": ("mkp.mzn", LP_MODELS / "mkp.mzn", SMALL / "mknap1-03.dzn", ""),
    "mkp-rootcut": ("mkp.mzn", LP_MODELS / "mkp.mzn", SMALL / "pb5.dzn", "root_cut=true"),
    "gap": ("gap-max.mzn", LP_MODELS / "gap-max.mzn", SMALL / "gap1-1.dzn", ""),
    "gap-rootcut-wdeg": (
        "gap-max.mzn",
        LP_MODELS / "gap-max.mzn",
        SMALL / "gap5-2.dzn",
        'root_cut=true;search="wdeg"',
    ),
    "ps": ("ps.mzn", PS_MODELS / "ps.mzn", DATA / "ps-tiny.dzn", ""),
    "ps-optional": ("ps.mzn", PS_MODELS / "ps.mzn", DATA / "ps-tiny.dzn", 'formulation="optional"'),
    "ps-no-energy": ("ps.mzn", PS_MODELS / "ps.mzn", DATA / "ps-tiny.dzn", "energy_rows=false"),
}
# Compiled but not solved here: too large to prove quickly. gap-min.mzn is the minimisation
# twin of gap-max.mzn (gapa..gapd); Gecode runs planning-scheduling with the jobs search.
PUBLISHED = ROOT / "lp-relaxation" / "instances" / "published"
HOOKER = ROOT / "planning-scheduling" / "instances" / "published" / "hooker"
COMPILE_ONLY = {
    "gap-min": ("gap-min.mzn", LP_MODELS / "gap-min.mzn", PUBLISHED / "gap" / "gapa-1.dzn", ""),
    "ps-jobs": (
        "ps.mzn",
        PS_MODELS / "ps.mzn",
        f"{HOOKER / 'c24j3m1.dzn'}:{PS_MODELS / 'search' / 'jobs.dzn'}",
        "",
    ),
}


def run(solver: str, model, data, defines: str, *args: str) -> subprocess.CompletedProcess:
    cmd = [str(MINIZINC), "--stdlib-dir", str(STDLIB), "--solver", str(CONFIGS / f"{solver}.msc")]
    if defines:
        cmd += ["-D", defines]
    return subprocess.run(
        [*cmd, *args, str(model), *str(data).split(":")],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )


def lines(path) -> list[str]:
    return [line for line in path.read_text().splitlines() if not line.startswith("%")]


@pytest.mark.parametrize("solver", SOLVERS)
@pytest.mark.parametrize("case", sorted(CASES) + sorted(COMPILE_ONLY))
def test_copy_compiles_like_the_original(solver, case, tmp_path):
    copy, original, data, defines = (CASES | COMPILE_ONLY)[case]
    if not all(Path(f).exists() for f in str(data).split(":")):
        pytest.skip(f"{data} is missing: run the instances' prepare step")
    out = []
    for i, model in enumerate([MODELS / copy, original]):
        fzn, ozn = tmp_path / f"{i}.fzn", tmp_path / f"{i}.ozn"
        run(solver, model, data, defines, "-c", "--fzn", str(fzn), "--ozn", str(ozn))
        out.append((lines(fzn), lines(ozn)))
    assert out[0] == out[1]


@pytest.mark.parametrize("solver", SOLVERS)
@pytest.mark.parametrize("case", sorted(CASES))
def test_lp_relaxation_proves_the_same_optimum(solver, case):
    copy, original, data, defines = CASES[case]

    def optimum(model, *flags):
        proc = run(
            solver,
            model,
            data,
            defines,
            "--output-mode",
            "json",
            "--output-objective",
            "-s",
            "--time-limit",
            "60000",
            *flags,
        )
        assert "==========" in proc.stdout, proc.stdout[-300:]
        if flags:
            assert '%%%mzn-stat: lpRelaxStatus="added"' in proc.stdout
        last = proc.stdout.rsplit("----------", 1)[0].rsplit("----------", 1)[-1]
        return json.loads(last[last.index("{") :])["_objective"]

    plain = optimum(original)
    assert optimum(MODELS / copy, "--lp-relax") == plain
    assert optimum(MODELS / copy, "--lp-relax", "--lp-relax-options", "default=exclude") == plain
    relax = ROOT / "software" / "minizinc" / "share" / "minizinc" / "lp_relax"
    assert (
        optimum(MODELS / copy, "--lp-relax", "--lp-relax-options", f"relax-library={relax}")
        == plain
    )
