"""Fast checks for the queueing-control experiment: no search.

- the four evaluations in evaluate.py agree, reproduce the paper's worked
  example, and the exact validator agrees with them;
- Wq and B, real and scaled, never increase when a switching point
  decreases (Berman, Wang and Sapna 2005, Theorem 1), the property the
  blackbox relies on;
- the blackbox library, built from source, returns evaluate.stable's
  integers bit for bit, is sound on random boxes against brute force,
  equals a naive restatement of its rule, every new bound follows from its
  exact reason alone, and with the ordering constraints it fails exactly on
  the boxes without a solution;
- the MiniZinc par evaluation and the table rows equal evaluate.stable's
  integers on every policy of the small instances;
- brute.py agrees between model and exact arithmetic, the instances
  regenerate, the validator rejects broken solutions, the run set is well
  formed, and the analysis checks catch what they should.

The solver cross-check is crosscheck.py; `make check` runs both.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import random
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from queueing import analysis, bench, brute, validate
from queueing import evaluate as qm
from queueing.instances import generate

HERE = Path(__file__).resolve().parent
QUEUEING = HERE.parent
BIG = 1 << 40


def params(inst: qm.Instance) -> dict[str, int]:
    return {
        "capacity": inst.S,
        "workers": inst.N,
        "arrival_rate": inst.lam,
        "service_rate": inst.mu,
        "back_room_min": inst.Bl,
        "scale": inst.scale,
    }


def small_instances() -> list[tuple[str, qm.Instance]]:
    return [(s, brute.instance(generate.SMALL / f"{s}.dzn")) for s in generate.small_stems()]


# ---------------------------------------------------------------------------
# Evaluation


def test_paper_example():
    """Terekhov and Beck (2008), Section 5.1: N = 3, S = 6, lambda = 15, mu = 3."""
    inst = qm.Instance(S=6, N=3, lam=15, mu=3, Bl=0)
    expected = {(0, 4, 5): 0.63171, (0, 1, 5): 0.508992, (0, 1, 2): 0.1116577, (3, 4, 5): 0.648305}
    for k, B in expected.items():
        for f in (qm.chain, qm.closed, qm.stable):
            assert abs(f(inst, k).B - B) < 5e-6, (k, f.__name__)
        assert abs(float(validate.exact_value(params(inst), list(k))[1]) - B) < 5e-6
    best = min(qm.stable(inst, k).Wq for k in qm.policies(inst) if qm.stable(inst, k).B >= 0.32)
    assert abs(best - 0.306323) < 5e-6


def test_evaluations_agree():
    """chain, chain_logspace, closed, stable and the exact validator agree."""
    rng = random.Random(1)
    worst = 0.0
    for _ in range(200):
        S = rng.randint(3, 30)
        N = rng.randint(1, min(S, 10))
        lam, mu = rng.randint(5, 99), rng.randint(1, 49)
        if rng.random() < 0.15:  # a segment with r = 1 exactly
            lam = rng.randint(1, N) * mu
        inst = qm.Instance(S=S, N=N, lam=lam, mu=mu, Bl=0)
        for _ in range(10):
            k = tuple(sorted(rng.sample(range(S), N)))
            wq, b = validate.exact_value(params(inst), list(k))
            exact = (float(wq), float(b))
            for f, tol in ((qm.chain, 1e-7), (qm.chain_logspace, 1e-9), (qm.closed, 1e-9),
                           (qm.stable, 1e-9)):  # fmt: skip
                v = f(inst, k)
                for a, e in ((v.Wq, exact[0]), (v.B, exact[1])):
                    err = abs(a - e) / max(1.0, abs(e))
                    assert err <= tol, (inst, k, f.__name__, v, exact)
                    if f is qm.stable:
                        worst = max(worst, err)
    assert worst < 1e-12


# ---------------------------------------------------------------------------
# Monotonicity


def decrements(inst: qm.Instance, k):
    for i in range(inst.N):
        lower = k[i - 1] if i > 0 else -1
        if k[i] - 1 > lower:
            yield k[:i] + (k[i] - 1,) + k[i + 1 :]


def check_step(inst, k, kd, v, vd) -> str | None:
    if not (vd.Wq <= v.Wq * (1 + 1e-12) and vd.B <= v.B + 1e-12 * max(1.0, v.B)):
        return "real"
    if qm.wq_int(inst, vd) > qm.wq_int(inst, v):
        return "wq_int"
    b, bd = qm.b_int(inst, v), qm.b_int(inst, vd)
    # A flip on the heavy-load plateau B = 0 cannot matter: every Bl >= 1.
    if bd > b and max(b, bd) >= inst.scale:
        return "b_int"
    return None


# QUEUEING_FULL=1 extends the grid to S <= 16 (9.7 million steps, about 2 minutes).
S_MAX = 16 if os.environ.get("QUEUEING_FULL") else 12


def test_monotone_exhaustive():
    """Every single-step decrement of every policy on a parameter grid (S <= 12)."""
    steps = 0
    for lam in (5, 12, 30, 60, 99):
        for mu in (1, 3, 7, 20, 49):
            for S in range(4, S_MAX + 1):
                for N in range(1, min(S, 9) + 1):
                    inst = qm.Instance(S=S, N=N, lam=lam, mu=mu, Bl=0)
                    if qm.n_policies(inst) > 20000:
                        continue
                    vals = {k: qm.stable(inst, k) for k in qm.policies(inst)}
                    for k, v in vals.items():
                        for kd in decrements(inst, k):
                            assert check_step(inst, k, kd, v, vals[kd]) is None, (inst, k, kd)
                            steps += 1
    assert steps > 500_000
    print(f"monotone: {steps} steps, S <= {S_MAX}")


def test_monotone_sampled_large():
    """Random policies of the paper's sizes (S up to 200, N up to 38)."""
    rng = random.Random(1)
    for _ in range(100):
        S = rng.randint(20, 200)
        N = rng.randint(2, min(38, S))
        inst = qm.Instance(S=S, N=N, lam=rng.randint(5, 99), mu=rng.randint(1, 49), Bl=0)
        for _ in range(10):
            k = tuple(sorted(rng.sample(range(S), N)))
            v = qm.stable(inst, k)
            for kd in decrements(inst, k):
                assert check_step(inst, k, kd, v, qm.stable(inst, kd)) is None, (inst, k, kd)


# ---------------------------------------------------------------------------
# The blackbox library


@pytest.fixture(scope="session")
def library(tmp_path_factory) -> Path:
    """The library, built from source with the flags install.sh uses."""
    build = tmp_path_factory.mktemp("blackboxes")
    src = QUEUEING / "blackboxes"
    subprocess.run(
        ["cmake", "-S", src, "-B", build, "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["cmake", "--build", build, "--parallel"], check=True, capture_output=True)
    (lib,) = [p for p in build.iterdir() if p.name.startswith("libqueue_bb.")]
    return lib


class Propagator:
    def __init__(self, path: Path) -> None:
        self.lib = ctypes.CDLL(str(path))
        self.lib.fzn_init.restype = ctypes.c_void_p
        self.lib.fzn_init.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_size_t]
        self.lib.fzn_clone.restype = ctypes.c_void_p
        self.lib.fzn_clone.argtypes = [ctypes.c_void_p]
        self.lib.fzn_free.argtypes = [ctypes.c_void_p]
        i64p, dp, sz = (
            ctypes.POINTER(ctypes.c_int64),
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_size_t,
        )
        self.lib.fzn_blackbox.argtypes = [ctypes.c_void_p, i64p, sz, dp, sz, i64p, sz, dp, sz]
        root = self.lib.fzn_init(None, 0)
        assert root
        self.instance = self.lib.fzn_clone(root)  # propagate through a clone, as a solver does
        self.lib.fzn_free(root)

    def __call__(self, inst: qm.Instance, box: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """box: N switching points, wq, b. Returns the same layout."""
        flat = [x for lb_ub in box for x in lb_ub]
        flat += [inst.S, inst.S, inst.lam, inst.lam, inst.mu, inst.mu, inst.scale, inst.scale]
        n = len(flat)
        src, dst = (ctypes.c_int64 * n)(*flat), (ctypes.c_int64 * n)()
        self.lib.fzn_blackbox(self.instance, src, n, None, 0, dst, n, None, 0)
        out = list(dst)
        return [(out[2 * i], out[2 * i + 1]) for i in range(len(box))]


@pytest.fixture(scope="session")
def prop(library) -> Propagator:
    return Propagator(library)


def point(prop, inst, k) -> tuple[int, int]:
    out = prop(inst, [(v, v) for v in k] + [(-BIG, BIG), (-BIG, BIG)])
    assert out[inst.N][0] == out[inst.N][1] and out[inst.N + 1][0] == out[inst.N + 1][1]
    return out[inst.N][0], out[inst.N + 1][0]


def test_library_equals_stable(prop):
    """Point boxes give evaluate.stable's integers exactly, and stay near the chain."""
    for S in range(2, 13):
        for N in range(1, min(S, 7) + 1):
            for lam, mu in ((5, 1), (15, 3), (12, 12), (30, 7), (99, 49), (99, 1), (5, 49)):
                inst = qm.Instance(S=S, N=N, lam=lam, mu=mu, Bl=1)
                for k in qm.policies(inst):
                    v = qm.stable(inst, k)
                    assert point(prop, inst, k) == (qm.wq_int(inst, v), qm.b_int(inst, v))
    rng = random.Random(2)
    for _ in range(300):
        S = rng.randint(20, 200)
        N = rng.randint(2, min(38, S))
        inst = qm.Instance(S=S, N=N, lam=rng.randint(5, 99), mu=rng.randint(1, 49), Bl=1)
        for _ in range(5):
            k = tuple(sorted(rng.sample(range(S), N)))
            v = qm.stable(inst, k)
            got = point(prop, inst, k)
            assert got == (qm.wq_int(inst, v), qm.b_int(inst, v))
            ref = qm.chain_logspace(inst, k)
            for a, b in ((got[0], inst.scale * ref.Wq), (got[1], inst.scale * ref.B)):
                assert abs(a - b) <= 1.0 + 1e-6 * max(1.0, abs(b))


def test_paper_shaving_example(prop):
    """Section 5.1 with Bl = 0.32: Bl-based shaving prunes k_2 to 4..5."""
    inst = qm.Instance(S=6, N=3, lam=15, mu=3, Bl=1)
    bl = math.ceil(0.32 * inst.scale)
    out = prop(inst, [(0, 3), (1, 4), (2, 5), (-BIG, BIG), (bl, BIG)])
    assert out[2] == (4, 5)


def reason(N: int, var: int, bound: int) -> set[tuple[int, int]]:
    """The exact blueprint of models/queue-reason.mzn: (variable, bound) pairs, 0 = lower."""
    if var >= N:
        return {(j, bound) for j in range(N)}
    return {(N, bound), (N + 1, bound)} | {(j, 1 - bound) for j in range(N) if j != var}


def naive(inst: qm.Instance, box, ev):
    """The documented rule by linear scans; None if the closure is empty."""
    N, S = inst.N, inst.S
    lo = [box[i][0] for i in range(N)]
    hi = [box[i][1] for i in range(N)]
    (wlo, whi), (blo, bhi) = box[N], box[N + 1]
    L, U = [0] * N, [0] * N
    for i in range(N):
        L[i] = max(lo[i], 0 if i == 0 else L[i - 1] + 1)
    for i in reversed(range(N)):
        U[i] = min(hi[i], S - 1 if i == N - 1 else U[i + 1] - 1)
    if any(L[i] > U[i] for i in range(N)):
        return None
    out = list(box)
    wl, bl = ev(tuple(L))
    wu, bu = ev(tuple(U))
    out[N] = (max(wlo, wl), min(whi, wu))
    out[N + 1] = (max(blo, bl), min(bhi, bu))
    for i in range(N):

        def gmin(v, i=i):
            x = L[:i] + [v]
            for j in range(i + 1, N):
                x.append(max(lo[j], x[-1] + 1))
            return tuple(x)

        def gmax(v, i=i):
            x = [v]
            for j in reversed(range(i)):
                x.insert(0, min(hi[j], x[0] - 1))
            return tuple(x + U[i + 1 :])

        ub = L[i] - 1
        for v in range(L[i], min(hi[i], S - N + i) + 1):
            w, b = ev(gmin(v))
            if w <= whi and b <= bhi:
                ub = v
            else:
                break
        lb = U[i] + 1
        for v in range(U[i], max(lo[i], i) - 1, -1):
            w, b = ev(gmax(v))
            if w >= wlo and b >= blo:
                lb = v
            else:
                break
        out[i] = (max(lo[i], lb), min(hi[i], ub))
    return out


def ordering(inst: qm.Instance, box):
    """Bounds propagation of k_0 >= 0, k_i < k_{i+1}, k_{N-1} < S."""
    box = list(box)
    N = inst.N
    for i in range(N):
        box[i] = (max(box[i][0], 0 if i == 0 else box[i - 1][0] + 1), box[i][1])
    for i in reversed(range(N)):
        box[i] = (box[i][0], min(box[i][1], inst.S - 1 if i == N - 1 else box[i + 1][1] - 1))
    return box


def empty(box) -> bool:
    return any(lb > ub for lb, ub in box)


def random_box(inst: qm.Instance, rng: random.Random, ev):
    N, S = inst.N, inst.S
    box = []
    for i in range(N):
        a, b = sorted(rng.randint(i, S - N + i) for _ in range(2))
        if rng.random() < 0.3:
            a, b = i, S - N + i
        box.append((a, b))
    w_min, b_min = ev(qm.k_hat(inst))
    w_max, b_max = ev(qm.k_hat_hat(inst))

    def bounds(lo, hi):
        r = rng.random()
        if r < 0.25:
            return (-BIG, BIG)
        a, b = sorted(rng.randint(lo - 2, hi + 2) for _ in range(2))
        return (-BIG, b) if r < 0.5 else (a, BIG) if r < 0.75 else (a, b)

    box.append(bounds(w_min, w_max))
    box.append(bounds(b_min, b_max))
    return box


def test_library_on_random_boxes(prop):
    """Sound, equal to the naive rule, exact blueprint, and fails exactly without solutions."""
    rng = random.Random(1)
    pruned = changed = no_solution = 0
    for _ in range(3000):
        S = rng.randint(3, 12)
        N = rng.randint(1, min(S, 6))
        lam, mu = rng.randint(5, 99), rng.randint(1, 49)
        if rng.random() < 0.2:
            lam = rng.randint(1, N) * mu
        inst = qm.Instance(S=S, N=N, lam=lam, mu=mu, Bl=1)
        cache: dict = {}

        def ev(k, inst=inst, cache=cache):
            if k not in cache:
                v = qm.stable(inst, k)
                cache[k] = (qm.wq_int(inst, v), qm.b_int(inst, v))
            return cache[k]

        box = random_box(inst, rng, ev)
        sols = [
            k
            for k in qm.policies(inst)
            if all(box[i][0] <= k[i] <= box[i][1] for i in range(N))
            and box[N][0] <= ev(k)[0] <= box[N][1]
            and box[N + 1][0] <= ev(k)[1] <= box[N + 1][1]
        ]
        out = prop(inst, box)
        # Sound: no solution in the box is removed.
        for k in sols:
            vals = list(k) + list(ev(k))
            assert all(out[j][0] <= vals[j] <= out[j][1] for j in range(N + 2)), (inst, box, k)
        # The rule as documented in blackboxes/queue_bb.cpp.
        expected = naive(inst, box, ev)
        assert out == (box if expected is None else expected), (inst, box, out, expected)
        changed += out != box
        # Blueprint: each new bound follows when everything outside its reason is relaxed.
        init = [(i, S - N + i) for i in range(N)] + [(-BIG, BIG), (-BIG, BIG)]
        for var in range(N + 2):
            for bound in (0, 1):
                if out[var][bound] == box[var][bound]:
                    continue
                pruned += 1
                keep = reason(N, var, bound)
                relaxed = [
                    tuple(box[j][bb] if (j, bb) in keep else init[j][bb] for bb in (0, 1))
                    for j in range(N + 2)
                ]
                r_out = prop(inst, relaxed)
                if bound == 0:
                    assert r_out[var][0] >= out[var][0], ("blueprint", inst, box, var, relaxed)
                else:
                    assert r_out[var][1] <= out[var][1], ("blueprint", inst, box, var, relaxed)
        # Fixpoint with the ordering constraints, as the solvers propagate.
        cur = box
        while True:
            nxt = ordering(inst, cur)
            if empty(nxt):
                cur = nxt
                break
            nxt = prop(inst, nxt)
            if nxt == cur or empty(nxt):
                cur = nxt
                break
            cur = nxt
        assert empty(cur) == (not sols), (inst, box, cur)
        no_solution += not sols
    assert changed > 1000 and pruned > 5000 and no_solution > 500


def test_library_rejects_bad_input(prop):
    """Unfixed parameters or a wrong size leave the bounds unchanged."""
    inst = qm.Instance(S=6, N=3, lam=15, mu=3, Bl=1)
    box = [(0, 3), (1, 4), (2, 5), (-BIG, BIG), (-BIG, BIG)]
    flat = [x for b in box for x in b] + [6, 6, 15, 15, 3, 4, 1_000_000, 1_000_000]
    n = len(flat)
    src, dst = (ctypes.c_int64 * n)(*flat), (ctypes.c_int64 * n)()
    prop.lib.fzn_blackbox(prop.instance, src, n, None, 0, dst, n, None, 0)
    assert list(dst) == flat
    assert prop(inst, box) != box  # with fixed parameters it does prune


# ---------------------------------------------------------------------------
# The MiniZinc models (flattening only)


def ints(label: str, text: str) -> list[int]:
    m = re.search(rf"^{label} \[(.*)\]$", text, re.MULTILINE)
    assert m, f"no {label} line"
    return [int(x) for x in m.group(1).split(",") if x.strip()]


@pytest.mark.parametrize("stem", generate.small_stems())
def test_table_rows_equal_stable(stem):
    """Every policy's scaled value in MiniZinc and every table row equal evaluate.stable."""
    if shutil.which("minizinc") is None:
        pytest.fail("minizinc is not on PATH: source env.sh")
    inst = brute.instance(generate.SMALL / f"{stem}.dzn")
    out = subprocess.run(
        ["minizinc", "--solver", "org.gecode.gecode", "-c", "--fzn", "/dev/null", "--ozn",
         "/dev/null", str(HERE / "table-dump.mzn"), str(generate.SMALL / f"{stem}.dzn")],
        capture_output=True, text=True, check=True, cwd=HERE,
    ).stdout  # fmt: skip
    flat, values, rows = ints("POLICIES", out), ints("VALUES", out), ints("ROWS", out)
    n = inst.N
    pols = [tuple(flat[i : i + n]) for i in range(0, len(flat), n)]
    assert pols == list(qm.policies(inst))
    want = []
    for p, wq, b in zip(pols, values[0::2], values[1::2], strict=True):
        v = qm.stable(inst, p)
        assert (wq, b) == (qm.wq_int(inst, v), qm.b_int(inst, v)), p
        if b >= inst.scale * inst.Bl:
            want.extend(p + (wq,))
    assert rows == want


@pytest.mark.parametrize("key", sorted(bench.MODELS))
def test_models_output_the_policy(key):
    """Every formulation outputs switching and waiting in JSON mode, as the validator needs."""
    if shutil.which("minizinc") is None:
        pytest.fail("minizinc is not on PATH: source env.sh")
    out = subprocess.run(
        ["minizinc", "--model-interface-only", str(bench.model_file(key)),
         str(generate.SMALL / "q-s008-1.dzn")],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    assert set(json.loads(out)["output"]) == {"switching", "waiting"}


def test_psums_finds_the_optimum():
    """Gecode finds the PSums optimum on q-s012-3 with the optimum's prefix fixed.

    Stock MiniZinc 2.11.0 prints a constant of this model with 16 digits, and
    Gecode then reports it unsatisfiable. This fails if software/minizinc
    loses the float printing fix (README, "PSums and MiniZinc's float printing").
    """
    if shutil.which("minizinc") is None:
        pytest.fail("minizinc is not on PATH: source env.sh")
    out = subprocess.run(
        ["minizinc", "--solver", "org.gecode.gecode", "-t", "60000", str(HERE / "psums-q-s012-3.mzn"),
         str(generate.SMALL / "q-s012-3.dzn")],
        capture_output=True, text=True, check=True, cwd=HERE,
    ).stdout  # fmt: skip
    assert "waiting = 195441;" in out


# ---------------------------------------------------------------------------
# Data, brute force and the validator


def test_instances_regenerate():
    assert generate.check() == []
    assert len(generate.paper_stems()) == 300


def test_brute_model_and_exact_arithmetic_agree():
    """On every small instance the feasible sets and optima are the same in both arithmetics."""
    for stem, inst in small_instances():
        model = {k: w for w, k in brute.feasible_values(inst, "model")}
        exact = {k: w for w, k in brute.feasible_values(inst, "exact")}
        assert model.keys() == exact.keys(), stem
        assert all(abs(model[k] - exact[k]) <= 1 for k in model), stem
        assert brute.optimum(inst) == brute.optimum(inst, "exact"), stem


def test_validator():
    _stem, inst = small_instances()[10]  # q-s012-2
    p = params(inst)
    best, k = brute.optimum(inst)
    assert validate.check(p, list(k), best) is None
    assert "objective" in validate.check(p, list(k), best + 1)
    assert "objective" in validate.check(p, list(k), best - 2)
    assert "increase" in validate.check(p, [k[1], k[0], *k[2:]], best)
    assert "expected" in validate.check(p, list(k)[:-1], best)
    assert "out of" in validate.check(p, [*k[:-1], inst.S], best)
    smallest = list(range(inst.N))  # infeasible by construction of every instance
    assert "below" in validate.check(p, smallest, 0)
    # ceil within the tolerance window: both neighbours of an integer are accepted.
    wq, _ = validate.exact_value(p, list(k))
    assert math.ceil(inst.scale * wq) == best
    assert isinstance(Fraction(wq), Fraction)


def test_validator_reads_the_dzn():
    row = {"data_file": str(generate.SMALL / "q-s012-2.dzn")}
    good = {"solution": {"switching": [0, 1, 2, 3, 4, 5, 7, 10, 11], "objective": 8013}}
    bad = {"solution": {"switching": [0, 1, 2, 3, 4, 5, 7, 10, 11], "objective": 8000}}
    assert validate.validate(row, good) is None
    assert validate.validate(row, bad) is not None


# ---------------------------------------------------------------------------
# The run set


def test_cells():
    policies = generate.paper_policies()
    for run_set, n in (("prelim", 20), ("all", 50)):
        c = bench.cells(run_set)
        assert {i for rows in c.values() for i, _ in rows} == set(bench.stems(run_set))
        assert len(bench.stems(run_set)) == n
        for setting, rows in c.items():
            for stem, key in rows:
                assert key in bench.formulations(run_set)[setting]
                assert bench.model_file(key).exists()
                if key == "table":
                    assert policies[stem] <= bench.TABLE_MAX_POLICIES
                if key == "psums":
                    assert analysis.capacity(stem) <= bench.PSUMS_MAX_S
    for key in bench.MODELS:
        assert bench.model_key(str(bench.model_file(key))) == key
    # Chuffed has both searches, and so does every solver.
    assert {"chuffed", "chuffed-free"} <= set(bench.SETTINGS)
    assert all(not s.endswith("-free") or s.removesuffix("-free") in bench.SETTINGS
               for s in bench.SETTINGS)  # fmt: skip


# ---------------------------------------------------------------------------
# The analysis


def synthetic() -> pd.DataFrame:
    def run(problem, model, setting, status, objective, objectives, time_s=1.0, nodes=10):
        return {
            "problem": problem,
            "model_key": model,
            "setting": setting,
            "configuration": setting,
            "solver_name": analysis.solver_of(setting),
            "free": setting.endswith("-free"),
            "S": analysis.capacity(problem),
            "status": status,
            "outcome": "solved" if status == "OPTIMAL_SOLUTION" else "limit",
            "objective": objective,
            "objectives": objectives,
            "time_s": time_s,
            "nodes": nodes,
            "failures": nodes // 2,
            "invalid_reason": None,
            "error": None,
        }

    return pd.DataFrame(
        [
            run("q-s010-1", "bb", "gecode", "OPTIMAL_SOLUTION", 5, [9, 5], 0.2, 5),
            run("q-s010-1", "flow", "gecode", "OPTIMAL_SOLUTION", 5, [7, 5], 2.0, 500),
            run("q-s010-1", "bb-dense", "gecode", "OPTIMAL_SOLUTION", 5, [5], 0.3, 5),
            run("q-s020-1", "bb", "gecode", "OPTIMAL_SOLUTION", 7, [7], 0.4, 9),
            run("q-s020-1", "flow", "gecode", "SATISFIED", 8, [8], 60.0, 9000),
        ]
    )


def test_analysis_checks_pass_on_good_runs():
    assert analysis.checks(synthetic()) == []


def test_analysis_checks_catch_errors():
    t = synthetic()
    t.at[0, "objectives"] = [5, 9]
    t.at[1, "objective"] = 4
    problems = analysis.checks(t)
    assert any("increases" in p for p in problems)
    assert any("different proved optima" in p for p in problems)
    t = synthetic()
    t.at[4, "objective"] = 6
    problems = analysis.checks(t)
    assert any("beats the proved optimum" in p for p in problems)


def test_analysis_unsat_is_wrong():
    t = synthetic()
    t.loc[len(t)] = t.iloc[4].to_dict() | {"model_key": "psums", "status": "UNSATISFIABLE",
                                          "objective": math.nan, "objectives": []}  # fmt: skip
    assert any("unsatisfiable" in p for p in analysis.checks(t))


def test_analysis_summary_and_pairs():
    t = analysis.measures(synthetic(), 60.0)
    t = analysis.full_grid(t, ["q-s010-1", "q-s020-1"], 60.0)
    # psums and table were not run: they count as not proved.
    assert not t[(t["model_key"] == "table")]["proved"].any()
    s = analysis.summary(t)
    (r,) = s.itertuples()
    assert (r.a, r.b) == ("flow", "bb")
    assert (r.proved_a, r.proved_b, r.instances, r.both_proved) == (1, 2, 2, 1)
    assert r.time_ratio == pytest.approx(10.0)
    assert r.node_ratio == pytest.approx(500 / 5)
    b = analysis.blueprint(t)
    assert b.iloc[0]["proved_b"] == 1


def test_analysis_best_config_by_proved_then_par2():
    t = analysis.measures(synthetic(), 60.0)
    t = analysis.full_grid(t, ["q-s010-1", "q-s020-1"], 60.0)
    # A run that does not prove counts twice the limit in PAR2.
    flow = t[(t["model_key"] == "flow")].set_index("problem")["par2"]
    assert flow.to_dict() == {"q-s010-1": 2.0, "q-s020-1": 120.0}
    assert analysis.best_config(t, "gecode", bench.BLACKBOX) == "bb"
    # bb-dense proves one instance, bb two: most proved wins over speed.
    t.loc[t["model_key"] == "bb", ["proved", "par2"]] = [False, 120.0]
    assert analysis.best_config(t, "gecode", bench.BLACKBOX) == "bb-dense"
    assert analysis.best_config(t, "chuffed", bench.BLACKBOX) is None


def test_analysis_ratios_are_floored():
    t = analysis.measures(synthetic(), 60.0)
    t.loc[t["model_key"] == "flow", ["nodes", "failures", "time"]] = [0, 0, 0.001]
    r = analysis.compare(t, "gecode", "flow", "bb")
    # Effort floors at 1 and time at 0.01 s on both sides, no +1 smoothing.
    assert r["node_ratio"] == pytest.approx(1 / 5)
    assert r["failure_ratio"] == pytest.approx(1 / 2)
    assert r["time_ratio"] == pytest.approx(0.01 / 0.2)
    # Unknown nodes (Huub) give NaN, not an error.
    t["nodes"] = math.nan
    assert math.isnan(analysis.compare(t, "gecode", "flow", "bb")["node_ratio"])


def test_run_sets():
    sets = bench.run_sets()
    assert {name: spec.timeout_s for name, spec in sets.items()} == bench.TIMEOUT_S
    assert sets["prelim"].cells == bench.cells("prelim")
    # The preliminary run set is the prototype's instances with every formulation.
    assert bench.formulations("prelim") == bench.FORMULATIONS
    assert bench.stems("prelim") == [
        s for s in generate.paper_stems() if int(s.rsplit("-", 1)[1]) <= 2
    ]


def test_final_grid():
    sets = bench.run_sets()
    policies = generate.paper_policies()
    assert bench.FINAL and set(bench.FINAL) <= set(sets)
    assert set(bench.FINAL_MODELS) == set(bench.GRID_SETTINGS)
    for setting, (plain, bb) in bench.FINAL_MODELS.items():
        assert plain in bench.PLAIN and bb in bench.BLACKBOX
        assert {plain, bb, *bench.ABLATIONS} <= set(bench.FORMULATIONS[setting])
    assert bench.FINAL_MODELS["gecode"] == ("flow", "bb")
    assert all(v == ("table", "bb") for s, v in bench.FINAL_MODELS.items() if s != "gecode")
    assert bench.ABLATIONS == ["bb-dense"]
    for name in bench.FINAL:
        spec = sets[name]
        assert spec.timeout_s == 300
        # The first five instances per capacity, in the generator's order.
        names = bench.stems(name)
        assert len(names) == 50
        for S in range(10, 101, 10):
            assert [s for s in names if analysis.capacity(s) == S] == [
                generate.name(S, i) for i in range(1, 6)
            ]
        assert set(spec.cells) == set(bench.GRID_SETTINGS)
        for setting, rows in spec.cells.items():
            plain, bb = bench.FINAL_MODELS[setting]
            keys = {m for _, m in rows}
            assert keys == {plain, bb, *bench.ABLATIONS}
            # The blackboxes run everywhere; the table only up to TABLE_MAX_POLICIES.
            for key in (bb, *bench.ABLATIONS, *([plain] if plain != "table" else [])):
                assert sorted(i for i, m in rows if m == key) == sorted(names)
            assert all(policies[i] <= bench.TABLE_MAX_POLICIES for i, m in rows if m == "table")


def test_highs_final_grid_runs_the_locked_highs_variants_at_300_s():
    sets = bench.final_highs_run_sets()
    assert list(sets) == ["highs"]  # the run set the analyses read for HiGHS
    spec = sets["highs"]
    assert spec.timeout_s == 300
    assert set(bench.HIGHS_FINAL_INSTANCES) <= set(bench.stems(bench.FINAL[0]))
    policies = generate.paper_policies()
    expected: dict[str, list[tuple[str, str]]] = {}
    for setting, key in bench.HIGHS_FINAL:
        assert key in bench.HIGHS_CELLS[setting]
        # The table filter leaves every cell in.
        assert all(bench.runs_on(i, key, policies[i]) for i in bench.HIGHS_FINAL_INSTANCES)
        expected.setdefault(setting, []).extend((i, key) for i in bench.HIGHS_FINAL_INSTANCES)
    assert spec.cells == expected
    # The main grid leaves HiGHS out.
    for name in bench.FINAL:
        assert not any(s.startswith("highs") for s in bench.run_sets()[name].cells)


def test_analysis_unsat_claim_is_not_proved():
    # The collector counts an unsatisfiability claim as solved; here it is wrong.
    t = synthetic()
    t.at[4, "status"] = "UNSATISFIABLE"
    t.at[4, "outcome"] = "solved"
    t = analysis.measures(t, 60.0)
    assert not t.at[4, "proved"] and t.at[4, "par2"] == 120.0


def test_analysis_fills_only_the_run_sets_formulations():
    t = analysis.measures(synthetic(), 300.0)
    t = analysis.full_grid(t, ["q-s010-1", "q-s020-1"], 300.0, bench.formulations("all"))
    keys = set(t[t["setting"] == "gecode"]["model_key"])
    assert keys == {"flow", "bb", "bb-dense"}
    assert t[(t["model_key"] == "bb-dense") & (t["problem"] == "q-s020-1")]["outcome"].tolist() == [
        "not run"
    ]
