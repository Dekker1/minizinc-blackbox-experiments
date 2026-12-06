"""Steady-state evaluation of Terekhov and Beck's queueing control problem.

The model-side reference: the instance generator, brute.py and the tests use
it, and `stable` is the arithmetic that the blackbox (blackboxes/queue_bb.cpp)
and the table (models/queue-eval.mzn) repeat operation by operation. The
solution validator (validate.py) does not use it. Problem P1 of Berman, Wang and Sapna (2005), as stated by
Terekhov and Beck (JAIR 2008):

- the front room holds at most S customers, arrivals are Poisson(lam),
  service times are exponential(mu);
- a policy is k_0 < k_1 < ... < k_{N-1} < k_N = S with k_0 >= 0: there are i
  workers in the front room whenever the number of customers j satisfies
  k_{i-1} + 1 <= j <= k_i, and none at j = k_0 (states below k_0 are
  transient and have probability 0);
- Wq is the expected waiting time in the queue, B = N - F the expected
  number of workers in the back room;
- minimise Wq subject to B >= Bl.

The design variant of Terekhov, Beck and Brown (ICAPS 2007) adds f
specialised front-room workers (k_i = i for i < f), x cross-trained workers
(N = x + f) and b specialised back-room workers, with B = b + x - F_cross.
`front` (= f) and `back` (= b) default to the P1 case, f = b = 0.

Three evaluations:

- `chain`: solves the birth-death chain's balance equations directly as a
  linear system (numpy). The independent reference.
- `closed`: the paper's PSums closed form, equations (14)-(17) and (9) of
  the 2008 paper, in plain floating point.
- `stable`: the closed form rearranged into sums of non-negative terms in log
  space, the arithmetic of blackboxes/queue_bb.cpp and models/queue-eval.mzn.

Integer scaling (the solvers' view): wq_int = ceil(scale * Wq) and
b_int = floor(scale * B), both computed from `stable`.
"""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Instance:
    S: int
    N: int
    lam: int
    mu: int
    Bl: int
    scale: int = 1_000_000
    front: int = 0  # specialised front-room workers f (design variant)
    back: int = 0  # specialised back-room workers b (design variant)

    @staticmethod
    def from_dzn(path: Path) -> Instance:
        text = Path(path).read_text()
        vals = {m.group(1): int(m.group(2)) for m in re.finditer(r"(\w+)\s*=\s*(-?\d+)\s*;", text)}
        return Instance(
            S=vals["capacity"],
            N=vals["workers"],
            lam=vals["arrival_rate"],
            mu=vals["service_rate"],
            Bl=vals["back_room_min"],
            scale=vals.get("scale", 1_000_000),
        )

    def r(self, i: int) -> float:
        """Ratio lam / (i mu) of segment i (1-based number of front workers)."""
        return self.lam / (i * self.mu)


@dataclass(frozen=True)
class Value:
    Wq: float
    B: float
    PS: float = float("nan")  # blocking probability P(S), set by `stable`


# --------------------------------------------------------------------------
# Policies
# --------------------------------------------------------------------------


def policies(inst: Instance):
    """All policies (k_0, ..., k_{N-1}) as tuples; k_N = S is implicit."""
    f = inst.front
    for rest in itertools.combinations(range(f, inst.S), inst.N - f):
        yield tuple(range(f)) + rest


def n_policies(inst: Instance) -> int:
    return math.comb(inst.S - inst.front, inst.N - inst.front)


def k_hat(inst: Instance) -> tuple[int, ...]:
    """Smallest policy: smallest Wq and B (Berman et al.)."""
    return tuple(range(inst.N))


def k_hat_hat(inst: Instance) -> tuple[int, ...]:
    """Largest policy: largest Wq and B."""
    f = inst.front
    return tuple(range(f)) + tuple(range(inst.S - inst.N + f, inst.S))


def valid(inst: Instance, k) -> bool:
    k = list(k)
    return (
        len(k) == inst.N
        and all(k[i] == i for i in range(inst.front))
        and all(a < b for a, b in itertools.pairwise(k))
        and k[0] >= 0
        and k[-1] < inst.S
    )


def workers(inst: Instance, k) -> list[int]:
    """w[j] = number of workers in the front room with j customers, j = 0..S."""
    ks = list(k) + [inst.S]
    w = [0] * (inst.S + 1)
    for i in range(1, inst.N + 1):
        for j in range(ks[i - 1] + 1, ks[i] + 1):
            w[j] = i
    return w


def back_room(inst: Instance, F_total: float, F_cross: float) -> float:
    if inst.front == 0 and inst.back == 0:
        return inst.N - F_total
    return inst.back + (inst.N - inst.front) - F_cross


# --------------------------------------------------------------------------
# Evaluations
# --------------------------------------------------------------------------


def chain(inst: Instance, k) -> Value:
    """Solve pi Q = 0, sum pi = 1 on states k_0..S as a linear system."""
    k0, S, f = k[0], inst.S, inst.front
    w = workers(inst, k)
    n = S - k0 + 1
    Q = np.zeros((n, n))
    for a in range(n):
        j = k0 + a
        if j < S:
            Q[a, a + 1] = inst.lam
        if a > 0:
            Q[a, a - 1] = w[j] * inst.mu
        Q[a, a] = -Q[a].sum()
    A = Q.T.copy()
    A[-1, :] = 1.0
    rhs = np.zeros(n)
    rhs[-1] = 1.0
    # Rescale columns: probabilities span many orders of magnitude.
    pi = np.linalg.solve(A, rhs)
    pi = np.maximum(pi, 0.0)
    pi /= pi.sum()
    js = np.arange(k0, S + 1)
    ws = np.array(w[k0:])
    Lq = float(np.dot(js - ws, pi))  # customers waiting (all present workers are busy)
    F = float(np.dot(ws, pi))
    F_cross = float(np.dot(np.maximum(ws - f, 0), pi))
    lam_eff = inst.lam * (1.0 - pi[-1])
    return Value(Wq=Lq / lam_eff, B=back_room(inst, F, F_cross))


def chain_logspace(inst: Instance, k) -> Value:
    """Detailed balance in log space, summed over all states (O(S)).

    Used for large S, where the linear system loses the small probabilities.
    """
    k0, S, f = k[0], inst.S, inst.front
    w = workers(inst, k)
    logu = [0.0]
    for j in range(k0 + 1, S + 1):
        logu.append(logu[-1] + math.log(inst.lam / (w[j] * inst.mu)))
    m = max(logu)
    u = np.exp(np.array(logu) - m)
    js = np.arange(k0, S + 1)
    ws = np.array(w[k0:])
    Z = u.sum()
    Lq = float(np.dot(js - ws, u)) / Z
    F = float(np.dot(ws, u)) / Z
    F_cross = float(np.dot(np.maximum(ws - f, 0), u)) / Z
    lam_eff = inst.lam * float(u[:-1].sum()) / Z
    return Value(Wq=Lq / lam_eff, B=back_room(inst, F, F_cross))


def closed(inst: Instance, k) -> Value:
    """The PSums closed form of Terekhov and Beck (2008), eqs. (14)-(17), (9).

    P(k_0) is fixed by the normalisation sum PSums(k_i) + P(k_N) = 1.
    """
    ks = list(k) + [inst.S]
    N, lam, mu, f = inst.N, inst.lam, inst.mu, inst.front
    P = [1.0]  # unnormalised, P(k_0) = 1
    psums = []
    Lk = []
    for i in range(N):
        r = lam / ((i + 1) * mu)
        d = ks[i + 1] - ks[i]
        P.append(r**d * P[i])  # eq. (15)
        if lam != (i + 1) * mu:
            ps = (1 - r**d) / (1 - r) * P[i]  # eq. (14)
            tail = r ** (d - 1) * (ks[i] - ks[i + 1]) + r**d * (ks[i + 1] - ks[i] - 1) + 1
            Li = ks[i] * ps + P[i] * r * tail / (1 - r) ** 2  # eq. (17), L(k_i)
        else:
            ps = P[i] * d
            Li = ks[i] * ps + P[i] * d * (d - 1) / 2
        psums.append(ps)
        Lk.append(Li)
    Z = sum(psums) + P[N]
    P = [p / Z for p in P]
    psums = [p / Z for p in psums]
    L = sum(Lk) / Z + inst.S * P[N]
    # eq. (16); the design variant counts cross-trained workers only.
    F = sum(i * (psums[i - 1] - P[i - 1] + P[i]) for i in range(1, N + 1))
    F_cross = sum((i - f) * (psums[i - 1] - P[i - 1] + P[i]) for i in range(f + 1, N + 1))
    Wq = L / (lam * (1 - P[N])) - 1 / mu  # eq. (9)
    return Value(Wq=Wq, B=back_room(inst, F, F_cross))


NEAR_ONE = 0.25


def stable(inst: Instance, k) -> Value:
    """Closed form as sums of non-negative terms, mirroring blackboxes/queue_bb.cpp.

    Segment i covers states k_i .. k_{i+1} - 1 with ratio r = lam/((i+1) mu).
    With e_i the unnormalised probability of k_i (log space, shifted by the
    largest log), its mass is (e_{i+1} - e_i) / (r - 1), its waiting
    customers c e_i + (c + m - 1) r^m e_i summed over m = 1..d-1, with
    c = k_i - i, and its back-room workers (N - i) e_i + (N - i - 1) times
    the rest. Segments with r near 1 are summed state by state.
    """
    ks = list(k) + [inst.S]
    N, lam, mu, f = inst.N, inst.lam, inst.mu, inst.front
    loga = [0.0]
    for i in range(N):
        loga.append(loga[i] + (ks[i + 1] - ks[i]) * math.log(lam / ((i + 1) * mu)))
    m = max(loga)
    e = [math.exp(a - m) for a in loga]
    Z = 0.0
    Lq = 0.0
    back = 0.0  # sum of (number of cross-trained in the back room) * u_j
    nx = N - f
    for i in range(N):
        r = lam / ((i + 1) * mu)
        d = ks[i + 1] - ks[i]
        c = ks[i] - i
        # rest = sum_{m=1}^{d-1} r^m e_i, hq = sum_{m=1}^{d-1} (m - 1) r^m e_i.
        if d == 1:
            rest = 0.0
            hq = 0.0
        elif abs(r - 1.0) < NEAR_ONE:
            rest = 0.0
            hq = 0.0
            t = e[i]
            for mm in range(1, d):
                t *= r
                rest += t
                hq += (mm - 1) * t
        else:
            n = d - 1
            rest = (e[i] * r - e[i + 1]) / (1.0 - r)
            # r e_i sum_{m<n} m r^m, using e_i r^d = e_{i+1}.
            hq = (r * r * e[i] - n * e[i + 1] + (n - 1) * r * e[i + 1]) / ((1.0 - r) * (1.0 - r))
        mass = e[i] + rest
        Z += mass
        Lq += c * mass + hq
        # Front workers: i at state k_i, i + 1 in the rest of the segment.
        back += min(nx, N - i) * e[i] + min(nx, N - i - 1) * rest
    Lq += (inst.S - N) * e[N]
    # Z holds the mass of every state but S; lam Z / (Z + e_N) is the
    # effective arrival rate, so Wq = Lq / (Z + e_N) / (lam Z / (Z + e_N)).
    Wq = Lq / (lam * Z)
    total = Z + e[N]
    PS = e[N] / total
    B = inst.back + back / total
    return Value(Wq=Wq, B=B, PS=PS)


def wq_int(inst: Instance, v: Value) -> int:
    return math.ceil(inst.scale * v.Wq)


def b_int(inst: Instance, v: Value) -> int:
    """floor(scale B). For P1 through B = N - (lam / mu)(1 - P(S)).

    Flow balance gives F = lam (1 - P(S)) / mu. Over most policies P(S) is
    negligible and B sits on the plateau N - lam / mu, often a multiple of
    1 / scale; summed state by state, rounding noise of 1e-15 flips the floor
    there. In this form the plateau is the exact integer
    scale (N mu - lam), and every rounding step is monotone in P(S).
    """
    if inst.front == 0 and inst.back == 0 and not math.isnan(v.PS):
        x = float(inst.scale * (inst.N * inst.mu - inst.lam))
        return math.floor((x + inst.scale * inst.lam * v.PS) / inst.mu)
    return math.floor(inst.scale * v.B)


def feasible(inst: Instance, v: Value) -> bool:
    return v.B >= inst.Bl


def brute_force(inst: Instance, evaluate=stable):
    """Optimal (wq_int, policy) over all policies, or None if infeasible."""
    best = None
    for k in policies(inst):
        v = evaluate(inst, k)
        if b_int(inst, v) >= inst.scale * inst.Bl:
            key = (wq_int(inst, v), k)
            if best is None or key < best:
                best = key
    return best
