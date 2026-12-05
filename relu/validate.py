"""The solution validator that analysis.py and crosscheck.py hand to the collector.

A solution is checked against the instance file and the trained network as
train/train_nets.py wrote it (nets/<net>.json: the unpruned integer weights).
It reads no static bounds and no MiniZinc code, so a wrong bound, a wrongly
removed neuron or a wrong decomposition cannot make a wrong solution pass:

- job is a permutation of 1..n (the identity for a fixed-order instance),
  every level and fan is in range, the fans keep to the budget and the levels
  to the ramp limit;
- theta[0] is the initial temperature, every theta[t] is the network's output
  for step t's inputs, recomputed here, and none exceeds the limit;
- the objective is the total level.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path


def parse_dzn(text: str) -> dict:
    """The scalar, string and flat list assignments of a generated data file."""
    text = re.sub(r"%[^\n]*", "", text)
    out = {}
    for name, value in re.findall(r"(\w+)\s*=\s*([^;]*);", text):
        value = value.strip()
        if value.startswith('"'):
            out[name] = value.strip('"')
        elif value.startswith("["):
            out[name] = [int(v) for v in value.strip("[]").split(",") if v.strip()]
        elif value in ("true", "false"):
            out[name] = value == "true"
        elif re.fullmatch(r"-?\d+", value):
            out[name] = int(value)
    return out


@cache
def load_instance(path: Path) -> dict:
    return parse_dzn(path.read_text())


@cache
def load_net(path: Path) -> tuple[list, dict]:
    """The hidden layers and the output layer of nets/<net>.json."""
    data = json.loads(path.read_text())
    return data["hidden_layers"], data["output"]


def forward(layers: list, out: dict, x: list[int]) -> int:
    """The temperature after a step, from (theta, level, fan, activity, ambient)."""
    h = list(x)
    for layer in layers:
        h = [
            max(0, b + sum(w * v for w, v in zip(row, h, strict=True))) >> layer["s"]
            for row, b in zip(layer["W"], layer["b"], strict=True)
        ]
    v = out["b"] + sum(w * a for w, a in zip(out["w"], h, strict=True))
    return x[0] + (v >> out["s"])  # >> is floor division by 2^s, also for v < 0


def check(layers: list, out: dict, inst: dict, sol: dict) -> str | None:
    """None for a valid solution of `inst`, else the first reason it is not."""
    n = inst["n_steps"]
    job, level, fan, theta = sol["job"], sol["level"], sol["fan"], sol["theta"]
    if len(job) != n or len(level) != n or len(fan) != n or len(theta) != n + 1:
        return "wrong array lengths"
    if sorted(job) != list(range(1, n + 1)):
        return f"job {job} is not a permutation of 1..{n}"
    if inst.get("fixed_order") and job != list(range(1, n + 1)):
        return f"job {job} breaks the fixed order"
    if any(not 0 <= v <= inst["max_level"] for v in level):
        return f"level out of range: {level}"
    if any(not 0 <= v <= inst["max_fan"] for v in fan):
        return f"fan out of range: {fan}"
    if sum(fan) > inst["fan_budget"]:
        return f"fan total {sum(fan)} over the budget {inst['fan_budget']}"
    for t in range(1, n):
        if abs(level[t] - level[t - 1]) > inst["ramp_limit"]:
            return f"ramp limit broken at step {t + 1}"
    if theta[0] != inst["theta_initial"]:
        return f"theta[0] = {theta[0]}, expected {inst['theta_initial']}"
    for t in range(n):
        x = [theta[t], level[t], fan[t], inst["activity"][job[t] - 1], inst["ambient"][t]]
        expected = forward(layers, out, x)
        if theta[t + 1] != expected:
            return f"theta[{t + 1}] = {theta[t + 1]}, the network gives {expected}"
        if theta[t + 1] > inst["theta_max"]:
            return f"theta[{t + 1}] = {theta[t + 1]} above the limit {inst['theta_max']}"
    objective = sol.get("objective")
    if objective is not None and objective != sum(level):
        return f"objective {objective} differs from the total level {sum(level)}"
    return None


def files(data_file: str) -> tuple[Path, Path]:
    """The network's JSON and the instance's .dzn among an instance row's data files."""
    net = inst = None
    for f in data_file.split(":"):
        p = Path(f)
        if p.parent.name == "nets":
            net = p.with_suffix(".json")
        elif p.suffix == ".dzn":
            inst = p
    if net is None or inst is None:
        raise ValueError(f"no network and instance among {data_file}")
    return net, inst


def validate(instance: dict, solution: dict) -> str | None:
    """None for a valid solution, else the reason (the collector's Validator)."""
    net_json, inst_dzn = files(instance["data_file"])
    inst = load_instance(inst_dzn)
    net_name = json.loads(net_json.read_text()).get("name", net_json.stem)
    if inst.get("instance_net") != net_name:
        return f"instance made for {inst.get('instance_net')}, the network is {net_name}"
    values = solution["solution"]
    missing = [k for k in ("job", "level", "fan", "theta") if k not in values]
    if missing:
        return f"the solution has no {', '.join(missing)}"
    layers, out = load_net(net_json)
    return check(layers, out, inst, values)
