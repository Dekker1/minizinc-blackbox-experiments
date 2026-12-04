#!/usr/bin/env python3
"""Generate benchmark instances: a .json for the Python side, a .dzn for MiniZinc.

Both come from one description so the two sides cannot drift apart -- a
difference between what the model constrains and what `is_feasible` accepts
would quietly invalidate every comparison.

    uv run python gen_data.py windfarm

Paths baked into the .dzn are absolute: the blackbox annotation's arguments are
passed to the program verbatim, and the solver's working directory is not ours
to predict.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from harness import write_instances

ROOT = Path(__file__).parent


def shim_library() -> Path:
    ext = {"Darwin": "dylib", "Windows": "dll"}.get(platform.system(), "so")
    lib = ROOT / "bb" / f"libbbshim.{ext}"
    if not lib.exists():
        raise SystemExit(f"{lib} missing -- run `make -C {ROOT} shim` or see bb/bbshim.c")
    return lib


def dzn_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(dzn_value(x) for x in v) + "]"
    return repr(v)


def write_dzn(path: Path, data: dict) -> None:
    path.write_text("".join(f"{k} = {dzn_value(v)};\n" for k, v in data.items()))


# --- table allocation --------------------------------------------------------

# --- wind farm ---------------------------------------------------------------

# IEA Wind Task 37 Case Study 1: circular sites of 16, 36 and 64 turbines, radii
# 1300/2000/3000 m, IEA 3.35 MW turbine (D = 130 m), minimum spacing 2D.
#
# Candidate sites follow Cazzaro & Pisinger (WES 8:1453, 2023): points around the
# boundary plus interior points on a grid. Deterministic -- no sampling anywhere,
# which is the whole reason for dropping WFLO-GGA, whose candidate set differed
# between sessions. Grid pitch is given in rotor diameters; their coarse setting
# of 1.7D on the 16-turbine site yields ~467 candidates, which is what we get.
#
#   (name, turbines, interior grid pitch in diameters)
WINDFARM_INSTANCES = [
    ("wf-16-coarse", 16, 1.7),
    ("wf-16-fine", 16, 1.1),
    ("wf-36-coarse", 36, 1.7),
    ("wf-36-fine", 36, 1.1),
    ("wf-64-coarse", 64, 1.7),
    ("wf-64-fine", 64, 1.3),
]
WINDFARM_BOUNDARY_POINTS = 360


def windfarm_candidates(radius: float, diameter: float, pitch_d: float) -> tuple[list, list]:
    """Boundary ring plus an interior grid, both deterministic.

    The boundary matters: optimal layouts push turbines to the perimeter, where
    they are least waked, so a purely interior grid would cap the achievable
    energy well below the published continuous optima.
    """
    import math

    pitch = pitch_d * diameter
    xs, ys = [], []
    for k in range(WINDFARM_BOUNDARY_POINTS):
        angle = 2 * math.pi * k / WINDFARM_BOUNDARY_POINTS
        xs.append(radius * math.cos(angle))
        ys.append(radius * math.sin(angle))

    steps = int(radius / pitch)
    for i in range(-steps, steps + 1):
        for j in range(-steps, steps + 1):
            x, y = i * pitch, j * pitch
            # Keep clear of the ring so interior points do not duplicate it.
            if math.hypot(x, y) <= radius - 0.5 * pitch:
                xs.append(x)
                ys.append(y)
    return xs, ys


def gen_windfarm(out_dir: Path) -> list[tuple[str, str, str]]:
    from py_wake.examples.data.iea37 import IEA37_WindTurbines, IEA37Site

    from bb.windfarm import SCALE, WindFarm, _registry, _wind_farm_model

    lib = shim_library()
    script = ROOT / "bb" / "windfarm.py"
    model = out_dir / "windfarm.mzn"
    diameter = float(IEA37_WindTurbines().diameter())
    rows = []

    for name, n_turbines, pitch_d in WINDFARM_INSTANCES:
        radius = float(IEA37Site(n_turbines).boundary_radius)
        xs, ys = windfarm_candidates(radius, diameter, pitch_d)

        # A single turbine alone can only be waked less than one in a farm, so
        # n_turbines of them bounds the farm's energy from above. Sound, and it
        # keeps the objective's domain from silently cutting off the optimum.
        wfm = _wind_farm_model(n_turbines)
        alone = float(wfm.aep([0.0], [0.0]).sum())
        max_aep = int(alone * n_turbines * 1000 * SCALE) + 1

        inst = WindFarm(
            name=name,
            n_turbines=n_turbines,
            candidates_x=xs,
            candidates_y=ys,
            min_spacing=2.0 * diameter,
            boundary_radius=radius,
            max_aep_scaled=max_aep,
        )
        _registry(inst)
        conflicts = inst.conflict_pairs()

        import numpy as np

        rng = np.random.default_rng(0)
        probe = inst.random_solution(rng)
        if not inst.is_feasible(probe):
            raise SystemExit(f"{name}: cannot place {n_turbines} turbines on this grid")
        attained = inst.evaluate(probe)
        if attained >= max_aep:
            raise SystemExit(f"{name}: {attained} exceeds the declared bound {max_aep}")

        json_path = out_dir / f"{name}.json"
        json_path.write_text(json.dumps({
            "name": name,
            "n_turbines": n_turbines,
            "candidates_x": xs,
            "candidates_y": ys,
            "min_spacing": 2.0 * diameter,
            "boundary_radius": radius,
            "max_aep_scaled": max_aep,
        }))

        dzn_path = out_dir / f"{name}.dzn"
        write_dzn(dzn_path, {
            "n_candidates": len(xs),
            "n_turbines": n_turbines,
            "n_conflicts": len(conflicts),
            "conflict_a": [a + 1 for a, _ in conflicts],
            "conflict_b": [b + 1 for _, b in conflicts],
            "max_aep": max_aep,
            "bb_lib": str(lib.resolve()),
            "bb_args": [sys.executable, str(script.resolve()), str(json_path.resolve())],
        })
        rows.append(("windfarm", str(model.resolve()), str(dzn_path.resolve())))
        print(f"  {name}: {len(xs)} candidates, {len(conflicts)} conflicting pairs")
    return rows


GENERATORS = {
    "windfarm": gen_windfarm,
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("benchmark", choices=sorted(GENERATORS))
    args = p.parse_args()

    out_dir = ROOT / "models" / args.benchmark
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = GENERATORS[args.benchmark](out_dir)
    write_instances(out_dir / "instances.csv", rows)
    print(f"wrote {len(rows)} instances to {out_dir}")


if __name__ == "__main__":
    main()
