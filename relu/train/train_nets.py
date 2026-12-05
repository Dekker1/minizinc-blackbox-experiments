#!/usr/bin/env python3
"""Train and quantise the thermal ReLU networks of the study.

Each network predicts the temperature after one control step from five
integer inputs (the ground truth is a lumped thermal model, true_delta below):

    theta     current temperature, 0.1 degC
    level     frequency level 0..20 (1.0 + 0.1 * level GHz)
    fan       fan level 0..10
    activity  switching activity of the running job, percent (40..100)
    ambient   ambient temperature, 0.1 degC

A float network 5 -> H -> ... -> H -> 1 (L hidden ReLU layers of width H) is
trained with Adam, folded to raw input units and quantised, so that the
integer network below is the model's definition of the dynamics:

    z1 = W1 x + b1               h1 = floor(max(0, z1) / 2^s1)
    zk = Wk h(k-1) + bk          hk = floor(max(0, zk) / 2^sk)    k = 2..L
    v  = w_out . hL + b_out      theta_next = theta + floor(v / 2^s_out)

Writes, per network, nets/<name>.json (weights and statistics),
nets/<name>.dzn (MiniZinc data), nets/<name>.txt (the blackbox library's text
format, without static bounds, five inputs) and nets/<name>-samples.csv
(exact outputs on random points, for the C++ unit test).

The networks in nets/ are committed: floating-point training can drift
between numpy versions, so a rerun need not reproduce them bit for bit.

Usage (from the repository root):
       uv run python relu/train/train_nets.py            (all networks in NETWORKS)
       uv run python relu/train/train_nets.py h16x2      (one network)
       uv run python relu/train/train_nets.py --text     (rewrite nets/*.txt from nets/*.json)
"""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent

INPUT_NAMES = ["theta", "level", "fan", "activity", "ambient"]
# Inclusive integer ranges of the training box, in model units.
INPUT_RANGE = [(150, 950), (0, 20), (0, 10), (40, 100), (150, 400)]

# name: (hidden width H, hidden layers L, seed)
NETWORKS = {
    "h8x2": (8, 2, 11),
    "h16x2": (16, 2, 7),
    "h32x2": (32, 2, 13),
    "h16x3": (16, 3, 17),
    "h32x3": (32, 3, 19),
}

# Fixed-point layout: layer-1 pre-activations have scale 2^Q1, hidden
# activations scale 2^A, later weights scale 2^QW.
Q1 = 14
A = 6
QW = 8


def true_delta(theta_c, level, fan, activity, ambient_c):
    """Temperature change in degC over one step of the ground-truth model."""
    freq = 1.0 + 0.1 * level
    power = 5.0 + 3.7 * activity * freq**3 + 8.0 * np.exp(0.025 * (theta_c - 50.0))
    conductance = 0.5 + 2.5 * (fan / 10.0) ** 0.7
    return 0.06 * (power - conductance * (theta_c - ambient_c))


def sample(rng, n):
    cols = [rng.integers(lo, hi + 1, size=n) for lo, hi in INPUT_RANGE]
    x = np.stack(cols, axis=1).astype(np.int64)
    delta = true_delta(x[:, 0] / 10.0, x[:, 1], x[:, 2], x[:, 3] / 100.0, x[:, 4] / 10.0)
    return x, 10.0 * delta  # target in 0.1 degC


def train_float(x, y, hidden, layers, seed, epochs=150, batch=256, lr=2e-3):
    rng = np.random.default_rng(seed)
    mu, sigma = x.mean(axis=0), x.std(axis=0)
    xn = (x - mu) / sigma
    y_mu, y_sigma = y.mean(), y.std()
    yn = (y - y_mu) / y_sigma

    sizes = [x.shape[1]] + [hidden] * layers + [1]
    ws, bs = [], []
    for fan_in, fan_out in itertools.pairwise(sizes):
        ws.append(rng.normal(0.0, np.sqrt(2.0 / fan_in), size=(fan_out, fan_in)))
        bs.append(np.zeros(fan_out))
    params = ws + bs
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    step = 0
    n = xn.shape[0]
    nl = len(ws)
    for epoch in range(epochs):
        order = rng.permutation(n)
        rate = lr * (0.5 * (1 + np.cos(np.pi * epoch / epochs)) + 0.02)
        for start in range(0, n, batch):
            idx = order[start : start + batch]
            acts = [xn[idx]]
            pre = []
            for k in range(nl):
                z = acts[-1] @ ws[k].T + bs[k]
                pre.append(z)
                acts.append(np.maximum(z, 0) if k < nl - 1 else z)
            delta = (acts[-1][:, 0] - yn[idx])[:, None] * (2.0 / len(idx))
            gw, gb = [None] * nl, [None] * nl
            for k in range(nl - 1, -1, -1):
                gw[k] = delta.T @ acts[k]
                gb[k] = delta.sum(axis=0)
                if k > 0:
                    delta = (delta @ ws[k]) * (pre[k - 1] > 0)
            grads = gw + gb
            step += 1
            for k, g in enumerate(grads):
                m[k] = 0.9 * m[k] + 0.1 * g
                v[k] = 0.999 * v[k] + 0.001 * g * g
                mh = m[k] / (1 - 0.9**step)
                vh = v[k] / (1 - 0.999**step)
                params[k] -= rate * mh / (np.sqrt(vh) + 1e-8)
    return ws, bs, (mu, sigma, y_mu, y_sigma)


def float_predict(ws, bs, norm, x):
    mu, sigma, y_mu, y_sigma = norm
    a = (x - mu) / sigma
    for k in range(len(ws) - 1):
        a = np.maximum(a @ ws[k].T + bs[k], 0)
    return (a @ ws[-1].T + bs[-1])[:, 0] * y_sigma + y_mu


def quantise(ws, bs, norm):
    """Fold normalisation into the weights and round to the fixed-point layout."""
    mu, sigma, y_mu, y_sigma = norm
    w1 = ws[0] / sigma[None, :]
    b1 = bs[0] - ws[0] @ (mu / sigma)
    layers = [
        {
            "W": np.round(w1 * 2**Q1).astype(np.int64),
            "b": np.round(b1 * 2**Q1).astype(np.int64),
            "s": Q1 - A,
        }
    ]
    for k in range(1, len(ws) - 1):
        layers.append(
            {
                "W": np.round(ws[k] * 2**QW).astype(np.int64),
                "b": np.round(bs[k] * 2 ** (A + QW)).astype(np.int64),
                "s": QW,
            }
        )
    out = {
        "w": np.round(ws[-1][0] * y_sigma * 2**QW).astype(np.int64),
        "b": int(np.round((bs[-1][0] * y_sigma + y_mu) * 2 ** (A + QW))),
        "s": A + QW,
    }
    return layers, out


def int_forward(layers, out, x):
    """Exact integer network on the rows of x."""
    h = x
    for layer in layers:
        h = np.maximum(h @ layer["W"].T + layer["b"], 0) >> layer["s"]
    v = h @ out["w"] + out["b"]
    return x[:, 0] + (v >> out["s"])


def interval_magnitude(layers, out):
    """Largest absolute intermediate value by interval arithmetic on the box."""
    lo = np.array([r[0] for r in INPUT_RANGE], dtype=np.int64)
    hi = np.array([r[1] for r in INPUT_RANGE], dtype=np.int64)
    worst = 0
    for layer in layers:
        wp, wn = np.maximum(layer["W"], 0), np.minimum(layer["W"], 0)
        zl, zu = wp @ lo + wn @ hi + layer["b"], wp @ hi + wn @ lo + layer["b"]
        worst = max(worst, int(np.abs(zl).max()), int(np.abs(zu).max()))
        lo, hi = np.maximum(zl, 0) >> layer["s"], np.maximum(zu, 0) >> layer["s"]
    wp, wn = np.maximum(out["w"], 0), np.minimum(out["w"], 0)
    vl, vu = wp @ lo + wn @ hi + out["b"], wp @ hi + wn @ lo + out["b"]
    return max(worst, abs(int(vl)), abs(int(vu)))


def write_outputs(name, layers, out, hidden, n_layers, seed, stats):
    data = {
        "name": name,
        "seed": seed,
        "inputs": INPUT_NAMES,
        "input_range": INPUT_RANGE,
        "hidden": hidden,
        "layers": n_layers,
        "stats": stats,
        "hidden_layers": [
            {"W": layer["W"].tolist(), "b": layer["b"].tolist(), "s": layer["s"]}
            for layer in layers
        ],
        "output": {"w": out["w"].tolist(), "b": out["b"], "s": out["s"]},
    }
    (ROOT / "nets").mkdir(exist_ok=True)
    (ROOT / "nets" / f"{name}.json").write_text(json.dumps(data, indent=1) + "\n")

    def ints(values):
        return ", ".join(str(int(v)) for v in values)

    later = [layer["W"] for layer in layers[1:]]
    w_hidden = (
        "w_hidden = array3d(2..n_layers, Neuron, Neuron, [])"
        if not later
        else "w_hidden = array3d(2..n_layers, Neuron, Neuron, [\n"
        + ",\n".join("    " + ints(np.ravel(w)) for w in later)
        + ",\n])"
    )
    text = (
        f"% Generated by train/train_nets.py; do not edit.\n"
        f"% Network {name}: seed {seed}, 5 -> {' -> '.join([str(hidden)] * n_layers)} -> 1.\n"
        f"% Mean absolute error against the ground truth: float {stats['mae_float']:.3f}, "
        f"integer {stats['mae_int']:.3f} (0.1 degC); target std {stats['target_std']:.1f}.\n\n"
        f'net_name = "{name}";\n'
        f"n_layers = {n_layers};\n"
        f"n_neurons = {hidden};\n"
        f"shift = [{ints(layer['s'] for layer in layers)}];\n"
        f"w_input = array2d(Neuron, Input, [\n    {ints(np.ravel(layers[0]['W']))},\n]);\n"
        f"{w_hidden};\n"
        f"bias = array2d(1..n_layers, Neuron, [\n"
        + ",\n".join("    " + ints(layer["b"]) for layer in layers)
        + ",\n]);\n"
        f"w_out = [{ints(out['w'])}];\n"
        f"b_out = {out['b']};\n"
        f"s_out = {out['s']};\n"
    )
    (ROOT / "nets" / f"{name}.dzn").write_text(text)


def write_text(name):
    """The blackbox library's text format (blackbox/nn_core.hpp, Net::parse)."""
    data = json.loads((ROOT / "nets" / f"{name}.json").read_text())
    layers = data["hidden_layers"]
    flat = [len(INPUT_NAMES), len(layers), data["hidden"]]
    flat += [layer["s"] for layer in layers] + [data["output"]["s"]]
    for layer in layers:
        flat += [v for row in layer["W"] for v in row] + layer["b"]
    flat += data["output"]["w"] + [data["output"]["b"], 0]
    (ROOT / "nets" / f"{name}.txt").write_text(",".join(map(str, flat)) + "\n")


def write_samples(name, layers, out, rng, n=500):
    """Exact integer outputs on random points, for the C++ unit test."""
    x, _ = sample(rng, n)
    y = int_forward(layers, out, x)
    lines = [",".join(map(str, list(row) + [int(o)])) for row, o in zip(x, y)]
    (ROOT / "nets" / f"{name}-samples.csv").write_text("\n".join(lines) + "\n")


def train_one(name):
    hidden, n_layers, seed = NETWORKS[name]
    rng = np.random.default_rng(seed)
    x, y = sample(rng, 40000)
    ws, bs, norm = train_float(x.astype(float), y, hidden, n_layers, seed)
    layers, out = quantise(ws, bs, norm)
    xt, yt = sample(np.random.default_rng(seed + 1000), 20000)
    pred_float = float_predict(ws, bs, norm, xt.astype(float))
    pred_int = int_forward(layers, out, xt)
    stats = {
        "mae_float": float(np.mean(np.abs(pred_float - yt))),
        "mae_int": float(np.mean(np.abs((pred_int - xt[:, 0]) - yt))),
        "target_std": float(yt.std()),
        "interval_magnitude": interval_magnitude(layers, out),
    }
    if stats["interval_magnitude"] >= 2**30:
        raise SystemExit(
            f"{name}: intermediate values reach {stats['interval_magnitude']}, beyond 2^30"
        )
    write_outputs(name, layers, out, hidden, n_layers, seed, stats)
    write_samples(name, layers, out, np.random.default_rng(seed + 2000))
    write_text(name)
    print(name, json.dumps(stats))


def main():
    if sys.argv[1:] == ["--text"]:
        for name in NETWORKS:
            write_text(name)
        return
    names = sys.argv[1:] or list(NETWORKS)
    for name in names:
        train_one(name)


if __name__ == "__main__":
    main()
