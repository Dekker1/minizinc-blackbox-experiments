"""Shared code for the time-dependent transition study.

Standard library only; imported by the generators, the converters, the
validator and the tests. Nothing here runs a solver.

Problem (TD-TSPTW form). One vehicle or machine leaves a depot, visits every
customer once and returns. Customer i has a service duration and a window on
its start time. Going from node i to node j when i ends (departs) at integer
time t arrives at arr_ij(t), a nondecreasing (FIFO) integer function. The
vehicle may wait. Objective: the return time at the depot.

Node numbering: 0-based customers 0..n-1 and the depot n in Python; the
MiniZinc models use 1..n and depot n + 1.

Two families of arrival functions:

* "sine": tr_ij(t) = ceil(base + amp1 (1 + sin(2 pi (t + shift1)/period1))/2
  + amp2 (1 + sin(2 pi (t + shift2)/period2))/2), arr = t + tr (the
  prototype's generator, evaluated in floating point exactly like
  blackbox/tdsine.cpp).
* "igp": the Ichoua-Gendreau-Potvin model. Each arc has a distance and a speed
  per time period; the travel time comes from integrating the speed, which
  gives a continuous piecewise-linear FIFO arrival function arr(t). The
  integer function is ceil(arr(t)), computed in exact rational arithmetic.

Every arrival function is also given as integer segments: on [b_k, b_{k+1})
arr(t) = ceil((P_k t + Q_k) / R_k). For igp these are the linear pieces (a
handful per arc); for sine they are the runs of constant transition time
(their number grows with the horizon). The segments feed the compact
piecewise-linear MiniZinc encoding and the piecewise-linear blackbox; the
tests check them against the direct evaluation on every integer time.
"""

from __future__ import annotations

import itertools
import json
import math
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path

SINE_COEFFS = ("base", "amp1", "period1", "shift1", "amp2", "period2", "shift2")


# ---------------------------------------------------------------------------
# Arrival functions
# ---------------------------------------------------------------------------


def sine_transition(c, t: int) -> int:
    """tr(t) for one sine coefficient tuple. Keep the operation order of tdsine.cpp."""
    base, amp1, period1, shift1, amp2, period2, shift2 = c
    x1 = 2.0 * math.pi * (t + shift1) / period1
    x2 = 2.0 * math.pi * (t + shift2) / period2
    f = base + amp1 * (1.0 + math.sin(x1)) / 2.0 + amp2 * (1.0 + math.sin(x2)) / 2.0
    return math.ceil(f)


def igp_arrival_exact(
    z: list[int], speeds: list[Fraction], dist: Fraction, t: Fraction
) -> Fraction:
    """Exact arrival time when departing at t over distance dist.

    z[p] is the start of period p (z[0] = 0, increasing); the last period
    lasts forever. speeds[p] > 0 is the speed in period p (distance per time
    unit).
    """
    p = 0
    while p + 1 < len(z) and z[p + 1] <= t:
        p += 1
    left = Fraction(dist)
    t = Fraction(t)
    while True:
        v = speeds[p]
        if p + 1 == len(z) or t + left / v <= z[p + 1]:
            return t + left / v
        left -= v * (z[p + 1] - t)
        t = Fraction(z[p + 1])
        p += 1


def igp_departure_exact(
    z: list[int], speeds: list[Fraction], dist: Fraction, a: Fraction
) -> Fraction:
    """Latest departure arriving exactly at a (inverse of igp_arrival_exact)."""
    q = 0
    while q + 1 < len(z) and z[q + 1] < a:
        q += 1
    left = Fraction(dist)
    a = Fraction(a)
    while True:
        v = speeds[q]
        if q == 0 or a - left / v >= z[q]:
            return a - left / v
        left -= v * (a - z[q])
        a = Fraction(z[q])
        q -= 1


def ceil_div(a: int, b: int) -> int:
    return -((-a) // b)


@dataclass
class Segment:
    """arr(t) = ceil((P t + Q) / R) for start <= t (up to the next segment)."""

    start: int
    P: int
    Q: int
    R: int

    def value(self, t: int) -> int:
        return ceil_div(self.P * t + self.Q, self.R)


def eval_segments(segs: list[Segment], t: int) -> int:
    k = 0
    while k + 1 < len(segs) and segs[k + 1].start <= t:
        k += 1
    return segs[k].value(t)


def segment_values(segs: list[Segment], lo: int, hi: int) -> list[int]:
    """arr(t) for t = lo..hi from the segments."""
    out = []
    for k, s in enumerate(segs):
        a = lo if k == 0 else max(lo, s.start)
        b = hi if k + 1 == len(segs) else min(hi, segs[k + 1].start - 1)
        out.extend(s.value(t) for t in range(a, b + 1))
    return out


def igp_segments(z, speeds, dist, lo: int, hi: int) -> list[Segment]:
    """Integer segments of ceil(arr(t)) over departure times lo..hi."""
    cand = {Fraction(lo), Fraction(hi)}
    for zp in z[1:]:
        if lo < zp < hi:
            cand.add(Fraction(zp))
        d = igp_departure_exact(z, speeds, dist, Fraction(zp))
        if lo < d < hi:
            cand.add(d)
    pts = sorted(cand)
    segs: list[Segment] = []
    covered = lo - 1  # last integer time already covered
    for a, b in itertools.pairwise(pts):
        first, last = max(math.ceil(a), covered + 1), math.floor(b)
        if first > last:
            continue  # no new integer in this piece
        fa = igp_arrival_exact(z, speeds, dist, a)
        fb = igp_arrival_exact(z, speeds, dist, b)
        slope = (fb - fa) / (b - a)
        icpt = fa - slope * a
        R = math.lcm(slope.denominator, icpt.denominator)
        P, Q = int(slope * R), int(icpt * R)
        covered = last
        if segs and (segs[-1].P, segs[-1].Q, segs[-1].R) == (P, Q, R):
            continue
        segs.append(Segment(first, P, Q, R))
    if not segs:
        fa = igp_arrival_exact(z, speeds, dist, Fraction(lo))
        segs.append(Segment(lo, 0, math.ceil(fa), 1))
    segs[0].start = lo
    return segs


def run_segments(fn, lo: int, hi: int) -> list[Segment]:
    """Segments of constant transition time arr(t) - t over lo..hi (any integer FIFO function)."""
    segs: list[Segment] = []
    prev = None
    for t in range(lo, hi + 1):
        tr = fn(t) - t
        if tr != prev:
            segs.append(Segment(t, 1, tr, 1))
            prev = tr
    return segs


# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------


@dataclass
class Instance:
    name: str
    family: str  # "sine" or "igp"
    n: int  # customers
    release: list[int]  # earliest start, per customer
    latest_start: list[int]
    duration: list[int]
    depot_ready: int
    depot_due: int  # latest return
    source: str = ""
    scale: int = 1
    # sine: coeff[i][j] = 7 ints over nodes 0..n (depot n); zeros give tr = 0.
    coeff: list | None = None
    # igp: exact rationals as strings ("a/b"): period starts z (z[0] = 0),
    # speed[i][j][p] and dist[i][j] over nodes 0..n.
    z: list | None = None
    speed: list | None = None
    dist: list | None = None
    # Optional arc mask over nodes 0..n (1 = arc exists), from the benchmark.
    arcs: list | None = None
    meta: dict = field(default_factory=dict)

    def _igp(self, i: int, j: int):
        cache = self.__dict__.setdefault("_igp_cache", {})
        if (i, j) not in cache:
            cache[i, j] = (
                [Fraction(x) for x in self.z],
                [Fraction(x) for x in self.speed[i][j]],
                Fraction(self.dist[i][j]),
            )
        return cache[i, j]

    # -- windows --------------------------------------------------------------
    @property
    def depot(self) -> int:
        return self.n

    def depart_window(self, i: int) -> tuple[int, int]:
        """Possible departure (end) times of node i."""
        if i == self.n:
            # With FIFO arrivals and waiting allowed, leaving the depot as soon
            # as it opens dominates every later departure.
            return self.depot_ready, self.depot_ready
        return self.release[i] + self.duration[i], self.latest_start[i] + self.duration[i]

    def arrive_limit(self, j: int) -> int:
        return self.depot_due if j == self.n else self.latest_start[j]

    # -- arrival functions ------------------------------------------------------
    def arrival(self, i: int, j: int, t: int) -> int:
        if self.family == "sine":
            return t + sine_transition(self.coeff[i][j], t)
        z, sp, d = self._igp(i, j)
        return math.ceil(igp_arrival_exact(z, sp, d, Fraction(t)))

    def segments(self, i: int, j: int) -> list[Segment]:
        lo, hi = self.depart_window(i)
        if self.family == "sine":
            return run_segments(lambda t: self.arrival(i, j, t), lo, hi)
        z, sp, d = self._igp(i, j)
        return igp_segments(z, sp, d, lo, hi)

    def arc_ok(self, i: int, j: int) -> bool:
        """Arc i -> j can be used at all: the earliest arrival meets j's latest start."""
        if i == j or (self.arcs is not None and not self.arcs[i][j]):
            return False
        lo, _ = self.depart_window(i)
        return self.arrival(i, j, lo) <= self.arrive_limit(j)

    def min_transition(self, i: int, j: int, segs: list[Segment] | None = None) -> int:
        """min over the departure window of i of arr_ij(t) - t."""
        lo, hi = self.depart_window(i)
        segs = segs if segs is not None else self.segments(i, j)
        best = None
        for k, s in enumerate(segs):
            a = max(lo, s.start)
            b = hi if k + 1 == len(segs) else min(hi, segs[k + 1].start - 1)
            if a > b:
                continue
            for t in (a, b):  # arr - t is monotone on a linear piece
                v = s.value(t) - t
                best = v if best is None else min(best, v)
        return best

    def save(self, path: Path) -> None:
        d = asdict(self)
        path.write_text(json.dumps(d))

    @staticmethod
    def load(path: Path) -> Instance:
        return Instance(**json.loads(Path(path).read_text()))


# ---------------------------------------------------------------------------
# Data files
# ---------------------------------------------------------------------------


def _matrix(name: str, rows) -> str:
    body = "\n  |".join(" " + ", ".join(str(v) for v in row) for row in rows)
    return f"{name} = [|{body}\n|];\n"


def _bool_matrix(name: str, rows) -> str:
    return _matrix(name, [["true" if v else "false" for v in row] for row in rows])


def nodes(inst: Instance) -> range:
    return range(inst.n + 1)


def write_all(inst: Instance, out: Path, table: bool = True) -> dict:
    """Write <name>.json, <name>.dzn (shared), <name>-pwl.dzn and, optionally, <name>-table.dzn.

    Returns size statistics.
    """
    out.mkdir(parents=True, exist_ok=True)
    inst.save(out / f"{inst.name}.json")
    N = list(nodes(inst))
    ok = [[inst.arc_ok(i, j) for j in N] for i in N]
    segs = {(i, j): inst.segments(i, j) for i in N for j in N if ok[i][j]}
    mintr = [[inst.min_transition(i, j, segs[i, j]) if ok[i][j] else 0 for j in N] for i in N]

    base = [
        f"% {inst.name} ({inst.family}) {inst.source}\n",
        f"n_customers = {inst.n};\n",
        f"release = {inst.release};\n",
        f"latest_start = {inst.latest_start};\n",
        f"duration = {inst.duration};\n",
        f"depot_ready = {inst.depot_ready};\n",
        f"depot_due = {inst.depot_due};\n",
        f"latest_departure = {inst.depart_window(inst.n)[1]};\n",
        _bool_matrix("arc_ok", ok),
        _matrix("min_transition", mintr),
    ]
    (out / f"{inst.name}.dzn").write_text("".join(base))

    # Segments, row-major over allowed arcs.
    first = [[0] * len(N) for _ in N]
    count = [[0] * len(N) for _ in N]
    s_start, s_p, s_q, s_r = [], [], [], []
    for i in N:
        for j in N:
            if not ok[i][j]:
                continue
            first[i][j] = len(s_start) + 1
            count[i][j] = len(segs[i, j])
            for s in segs[i, j]:
                s_start.append(s.start)
                s_p.append(s.P)
                s_q.append(s.Q)
                s_r.append(s.R)
    pwl = [
        f"% {inst.name}: arrival segments arr(t) = ceil((P t + Q) / R) from seg_start on\n",
        _matrix("seg_first", first),
        _matrix("seg_count", count),
        f"seg_start = {s_start};\n",
        f"seg_p = {s_p};\n",
        f"seg_q = {s_q};\n",
        f"seg_r = {s_r};\n",
    ]
    (out / f"{inst.name}-pwl.dzn").write_text("".join(pwl))
    stats = {"segments": len(s_start), "arcs": sum(map(sum, ok))}

    if table:
        entries = 0
        offset = [[0] * len(N) for _ in N]
        with (out / f"{inst.name}-table.dzn").open("w") as fh:
            fh.write(
                f"% {inst.name}: arrival tables, one block per allowed arc over the departure window\n"
            )
            fh.write("arrival_table = [\n")
            for i in N:
                lo, hi = inst.depart_window(i)
                for j in N:
                    if not ok[i][j]:
                        continue
                    # From the segments (fast, integer); tests/check_data.py checks
                    # them against the direct evaluation on every integer time.
                    vals = segment_values(segs[i, j], lo, hi)
                    offset[i][j] = entries
                    entries += len(vals)
                    fh.write(",".join(map(str, vals)))
                    fh.write(",\n")
            fh.write("];\n")
            fh.write(_matrix("table_offset", offset))
        stats["table_entries"] = entries
    if inst.family == "sine":
        # Coefficients for the sine blackbox.
        sine = [f"% {inst.name}: sine coefficients for the sine blackbox\n"]
        for k, cname in enumerate(SINE_COEFFS):
            sine.append(_matrix(f"tr_{cname}", [[inst.coeff[i][j][k] for j in N] for i in N]))
        (out / f"{inst.name}-sine.dzn").write_text("".join(sine))
    stats["n"] = inst.n
    stats["segments_per_arc"] = round(stats["segments"] / max(1, stats["arcs"]), 2)
    (out / f"{inst.name}.stats.json").write_text(json.dumps(stats))
    return stats


# ---------------------------------------------------------------------------
# Validation (independent of the models and of the segment data)
# ---------------------------------------------------------------------------


def tour_from_succ(inst: Instance, succ: list[int]) -> list[int] | None:
    """0-based customer order from the 1-based successor array (depot n + 1)."""
    n = inst.n
    if len(succ) != n + 1:
        return None
    seq = []
    node = succ[n]
    while node != n + 1:
        if not 1 <= node <= n or len(seq) > n:
            return None
        seq.append(node - 1)
        node = succ[node - 1]
    return seq if sorted(seq) == list(range(n)) else None


def validate(inst: Instance, sol: dict) -> str | None:
    """None if the solution is feasible under the true arrival functions and its objective is right.

    sol has "succ" (1-based, depot n + 1), "start" (customers), "depart" and
    "objective" (= return time).
    """
    seq = tour_from_succ(inst, sol["succ"])
    if seq is None:
        return "successor array is not one tour through the depot and all customers"
    start, dep, ret = sol["start"], sol["depart"], sol["objective"]
    if len(start) != inst.n:
        return "wrong number of start times"
    if dep < inst.depot_ready:
        return "departure before the depot opens"
    for i in range(inst.n):
        if not inst.release[i] <= start[i] <= inst.latest_start[i]:
            return f"customer {i + 1} starts at {start[i]} outside [{inst.release[i]}, {inst.latest_start[i]}]"
    prev, t = inst.n, dep
    for k in seq:
        need = inst.arrival(prev, k, t)
        if start[k] < need:
            return f"customer {k + 1} starts at {start[k]} < arrival {need}"
        prev, t = k, start[k] + inst.duration[k]
    back = inst.arrival(prev, inst.n, t)
    # Waiting is allowed everywhere, also before entering the depot, so a
    # reported return time above the earliest return is feasible (Chuffed's
    # free search reports such intermediate solutions); the proven optimum is
    # always the earliest return.
    if ret < back:
        return f"objective {ret} < earliest return time {back}"
    if ret > inst.depot_due:
        return f"return {ret} after the depot closes ({inst.depot_due})"
    return None


def earliest_tour(inst: Instance, seq: list[int]) -> int | None:
    """Return time of the earliest schedule of a fixed order (optimal for that order by FIFO), None if infeasible."""
    prev, t = inst.n, inst.depot_ready
    for k in seq:
        s = max(inst.release[k], inst.arrival(prev, k, t))
        if s > inst.latest_start[k]:
            return None
        prev, t = k, s + inst.duration[k]
    back = inst.arrival(prev, inst.n, t)
    return back if back <= inst.depot_due else None
