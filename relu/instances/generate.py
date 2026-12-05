#!/usr/bin/env python3
"""Generate the thermal scheduling instances, one set per network.

An instance has n jobs with random switching activities, an afternoon
ambient profile, a start temperature below the limit and a fan budget of
about `fan_per_step` levels per step, so that the thermal limit binds: the
network decides how much frequency each step can afford.

For each instance and its network the generator also computes, offline and
exactly, by enumerating every integer point of each step's input box:

  theta_lo[t]   the smallest temperature reachable after step t
                (theta_lo[0] = theta_initial), and
  z_lo, z_hi    the range of every pre-activation over step t's input box
                theta in theta_lo[t-1] .. theta_max, level in 0..max_level,
                fan in 0..max_fan, activity in the instance's activities,
                with the step's ambient temperature.

Every model gets these. They are the tightest static bounds possible for
this box (tighter than LP or interval bounds, Tjeng et al. 2019), which gives
the decomposition its best chance and lets both formulations drop the
neurons that are constant on the box.

Usage (from the repository root, about a minute for everything):
       uv run python relu/instances/generate.py           writes relu/instances/<net>/<name>.dzn
       uv run python relu/instances/generate.py --test    only the cross-check instances
       uv run python relu/instances/generate.py --check   regenerates into a temporary
                                                          directory and compares
       uv run python relu/instances/generate.py --list    prints the instance table
"""

from __future__ import annotations

import argparse
import filecmp
import json
import math
import random
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

NETS = ["h8x2", "h16x2", "h32x2", "h16x3", "h32x3"]

# name: (steps, seed, theta_initial, theta_max, fan budget per step, fixed order)
# Seeds are per name, so an instance has the same jobs for every network.
# "p": the job order is a decision (dispatching plus control); "c": job t runs
# in step t (control only).
SPECS = {
    "p3a": (3, 41, 600, 650, 1.7, False),
    "p3b": (3, 42, 610, 660, 1.5, False),
    "p4a": (4, 3, 600, 650, 1.7, False),
    "p4b": (4, 4, 610, 670, 2.5, False),
    "p5a": (5, 5, 600, 650, 1.7, False),
    "p5b": (5, 6, 600, 680, 1.5, False),
    "p6a": (6, 7, 600, 650, 1.7, False),
    "c4a": (4, 43, 600, 650, 1.7, True),
    "c4b": (4, 44, 610, 660, 1.5, True),
    "c5a": (5, 5, 600, 650, 1.7, True),
    "c5b": (5, 26, 610, 660, 1.4, True),
    "c6a": (6, 7, 600, 650, 1.7, True),
    "c6b": (6, 27, 590, 640, 1.5, True),
    "c7a": (7, 21, 620, 680, 2.0, True),
    "c8a": (8, 9, 600, 660, 1.7, True),
    "c10a": (10, 10, 600, 670, 1.7, True),
    "c12a": (12, 23, 600, 660, 1.5, True),
    "c16a": (16, 24, 600, 660, 1.5, True),
    "c20a": (20, 25, 600, 670, 1.5, True),
}

# Tiny instances for the solver cross-check (tests/cross_check.py), small
# enough for every configuration to prove optimality.
TEST_SPECS = {
    "t2a": (2, 31, 600, 640, 1.5, False),
    "t3a": (3, 1, 600, 650, 1.7, False),
    "t3b": (3, 2, 620, 660, 1.0, False),
    "t4c": (4, 32, 600, 650, 1.7, True),
}

MAX_LEVEL = 20
MAX_FAN = 10
RAMP = 6


def load_net(name):
    data = json.loads((ROOT / "nets" / f"{name}.json").read_text())
    layers = [
        {"W": np.array(l["W"], dtype=np.int64), "b": np.array(l["b"], dtype=np.int64), "s": l["s"]}
        for l in data["hidden_layers"]
    ]
    out = {
        "w": np.array(data["output"]["w"], dtype=np.int64),
        "b": data["output"]["b"],
        "s": data["output"]["s"],
    }
    return layers, out


def box_points(theta_lo, theta_hi, activities, ambient):
    th = np.arange(theta_lo, theta_hi + 1)
    lv = np.arange(0, MAX_LEVEL + 1)
    fn = np.arange(0, MAX_FAN + 1)
    ac = np.array(sorted(set(activities)))
    grid = np.meshgrid(th, lv, fn, ac, indexing="ij")
    x = np.stack([g.ravel() for g in grid] + [np.full(grid[0].size, ambient)], axis=1)
    return x.astype(np.int64)


def step_bounds(layers, out, x, chunk=200000):
    """Exact pre-activation ranges and output range over the points x."""
    zlo = [np.full(l["W"].shape[0], np.iinfo(np.int64).max) for l in layers]
    zhi = [np.full(l["W"].shape[0], np.iinfo(np.int64).min) for l in layers]
    ymin = None
    for start in range(0, x.shape[0], chunk):
        xc = x[start : start + chunk]
        h = xc
        for k, l in enumerate(layers):
            z = h @ l["W"].T + l["b"]
            zlo[k] = np.minimum(zlo[k], z.min(axis=0))
            zhi[k] = np.maximum(zhi[k], z.max(axis=0))
            h = np.maximum(z, 0) >> l["s"]
        y = xc[:, 0] + ((h @ out["w"] + out["b"]) >> out["s"])
        ymin = y.min() if ymin is None else min(ymin, y.min())
    return zlo, zhi, int(ymin)


def instance_data(name, spec):
    steps, seed, theta_initial, theta_max, fan_per_step, fixed_order = spec
    rng = random.Random(seed)
    activity = [rng.randint(45, 100) for _ in range(steps)]
    # Ambient rises from 30 to 35 degC and falls back (0.1 degC units).
    ambient = [round(300 + 50 * math.sin(math.pi * (t + 0.5) / steps)) for t in range(steps)]
    return {
        "n_steps": steps,
        "activity": activity,
        "ambient": ambient,
        "theta_initial": theta_initial,
        "theta_max": theta_max,
        "fan_budget": round(fan_per_step * steps),
        "fixed_order": fixed_order,
    }


def write(net, name, spec, directory=HERE):
    layers, out = load_net(net)
    d = instance_data(name, spec)
    theta_lo = [d["theta_initial"]]
    zlo_all, zhi_all = [], []
    for t in range(d["n_steps"]):
        acts = [d["activity"][t]] if d["fixed_order"] else d["activity"]
        x = box_points(theta_lo[-1], d["theta_max"], acts, d["ambient"][t])
        zlo, zhi, ymin = step_bounds(layers, out, x)
        zlo_all.append(zlo)
        zhi_all.append(zhi)
        theta_lo.append(min(d["theta_max"], max(150, ymin)))
    n_layers = len(layers)
    width = layers[0]["W"].shape[0]

    def arr3(vals):
        flat = [str(int(v)) for per_step in vals for per_layer in per_step for v in per_layer]
        return f"array3d(Step, Layer, Neuron, [{', '.join(flat)}])"

    text = (
        f"% Generated by instances/generate.py ({net}/{name}).\n"
        f'instance_net = "{net}";\n'
        f"n_steps = {d['n_steps']};\n"
        f"activity = {d['activity']};\n"
        f"max_level = {MAX_LEVEL};\n"
        f"max_fan = {MAX_FAN};\n"
        f"ambient = {d['ambient']};\n"
        f"theta_initial = {d['theta_initial']};\n"
        f"theta_max = {d['theta_max']};\n"
        f"fan_budget = {d['fan_budget']};\n"
        f"ramp_limit = {RAMP};\n"
        f"fixed_order = {str(d['fixed_order']).lower()};\n"
        f"theta_lo = array1d(Moment, {theta_lo});\n"
        f"z_lo = {arr3(zlo_all)};\n"
        f"z_hi = {arr3(zhi_all)};\n"
    )
    (directory / net).mkdir(parents=True, exist_ok=True)
    (directory / net / f"{name}.dzn").write_text(text)
    # Neuron statistics: constant (removed), stable active, unstable.
    const = active = unstable = 0
    for t in range(d["n_steps"]):
        for k, l in enumerate(layers):
            s = l["s"]
            for j in range(width):
                lo, hi = int(zlo_all[t][k][j]), int(zhi_all[t][k][j])
                if (max(0, lo) >> s) == (max(0, hi) >> s):
                    const += 1
                elif lo >= 0:
                    active += 1
                else:
                    unstable += 1
    return {
        "net": net,
        "name": name,
        "steps": d["n_steps"],
        "neurons_per_step": n_layers * width,
        "constant": const,
        "stable_active": active,
        "unstable": unstable,
        "theta_lo": theta_lo,
    }


def generate(specs, out=HERE, quiet=False):
    """Write every network's instances of `specs` to out/<net>/; return their statistics."""
    stats = []
    for net in NETS:
        for name, spec in specs.items():
            s = write(net, name, spec, out)
            stats.append(s)
            if not quiet:
                print(
                    f"{net}/{name}: {s['steps']} steps, per step {s['neurons_per_step']} neurons;"
                    f" total constant {s['constant']}, stable active {s['stable_active']},"
                    f" unstable {s['unstable']}; theta_lo {s['theta_lo']}"
                )
    return stats


def check(specs):
    """The names of committed instance files of `specs` that do not regenerate identically."""
    with tempfile.TemporaryDirectory() as tmp:
        generate(specs, Path(tmp), quiet=True)
        return [
            f"{net}/{name}.dzn"
            for net in NETS
            for name in specs
            if not filecmp.cmp(Path(tmp) / net / f"{name}.dzn", HERE / net / f"{name}.dzn", False)
        ]


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--test", action="store_true", help="only the cross-check instances")
    p.add_argument("--list", action="store_true", help="print the instance table")
    p.add_argument("--check", action="store_true", help="compare with the committed files")
    args = p.parse_args()
    if args.list:
        for name, spec in SPECS.items():
            print(name, instance_data(name, spec))
        return
    specs = TEST_SPECS if args.test else {**SPECS, **TEST_SPECS}
    if args.check:
        bad = check(specs)
        for name in bad:
            print(f"DIFFERS {name}")
        raise SystemExit(1 if bad else 0)
    stats = generate(specs)
    if not args.test:
        (HERE / "neuron-stats.json").write_text(json.dumps(stats, indent=1) + "\n")


if __name__ == "__main__":
    main()
