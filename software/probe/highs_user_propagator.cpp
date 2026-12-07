// Random small MIPs with a user propagator, checked against brute force.
//
// Each instance has n integer columns with domains 0..d, random <= rows, a
// random objective, and a constraint HiGHS sees only through a user
// propagator: a random set of forbidden assignments. The propagator runs in
// one of two modes:
//   check   rejects only fixed forbidden assignments (lazy enforcement)
//   bounds  also shaves bounds that no allowed assignment inside the box
//           supports, and reports an empty box as infeasible
// Each mode runs without reasons, rejecting by its return value, and with
// reasons (every bound depends on every bound), rejecting with an empty
// domain, which conflict analysis then explains. The test compares HiGHS's
// status and objective with exhaustive enumeration, and checks that the
// returned solution is allowed.
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <set>
#include <vector>

#include "interfaces/highs_c_api.h"

struct Instance {
  int n, d;
  std::vector<double> cost;
  std::vector<std::vector<double>> rows;  // coefficients
  std::vector<double> rhs;                // row <= rhs
  std::set<std::vector<int>> forbidden;
  bool bounds_mode;
  bool explained;
  long calls = 0;
};

static bool allowed(const Instance& in, const std::vector<int>& x) {
  return in.forbidden.count(x) == 0;
}

static bool rows_ok(const Instance& in, const std::vector<int>& x) {
  for (size_t r = 0; r < in.rows.size(); ++r) {
    double a = 0;
    for (int j = 0; j < in.n; ++j) a += in.rows[r][j] * x[j];
    if (a > in.rhs[r] + 1e-9) return false;
  }
  return true;
}

// Enumerate every assignment in the box [lo, hi], calling f on each.
template <class F>
static void enumerate(int n, const std::vector<int>& lo, const std::vector<int>& hi, F f) {
  std::vector<int> x(lo);
  if (n == 0) { f(x); return; }
  for (int j = 0; j < n; ++j) if (lo[j] > hi[j]) return;
  while (true) {
    f(x);
    int j = 0;
    while (j < n && x[j] == hi[j]) { x[j] = lo[j]; ++j; }
    if (j == n) return;
    ++x[j];
  }
}

static HighsInt propagate(void* data, HighsInt num_col, const double* lower,
                          const double* upper, double* new_lower, double* new_upper) {
  Instance& in = *static_cast<Instance*>(data);
  ++in.calls;
  std::vector<int> lo(num_col), hi(num_col);
  bool fixed = true;
  for (int j = 0; j < num_col; ++j) {
    lo[j] = (int)std::ceil(lower[j] - 1e-6);
    hi[j] = (int)std::floor(upper[j] + 1e-6);
    if (lo[j] != hi[j]) fixed = false;
  }
  // Without reasons, reject by the return value; with them, by an empty
  // domain for column 0.
  auto reject = [&]() -> HighsInt {
    if (!in.explained) return 1;
    new_lower[0] = 1;
    new_upper[0] = 0;
    return 0;
  };
  if (!in.bounds_mode) {
    if (fixed && !allowed(in, lo)) return reject();
    return 0;
  }
  // Bounds mode: the hull of the allowed assignments in the box.
  std::vector<int> slo(num_col, 1 << 30), shi(num_col, -(1 << 30));
  bool any = false;
  enumerate(num_col, lo, hi, [&](const std::vector<int>& x) {
    if (!allowed(in, x)) return;
    any = true;
    for (int j = 0; j < num_col; ++j) {
      slo[j] = std::min(slo[j], x[j]);
      shi[j] = std::max(shi[j], x[j]);
    }
  });
  if (!any) return reject();
  for (int j = 0; j < num_col; ++j) { new_lower[j] = slo[j]; new_upper[j] = shi[j]; }
  return 0;
}

int main(int argc, char** argv) {
  int trials = argc > 1 ? atoi(argv[1]) : 300;
  int extra_cols = argc > 2 ? atoi(argv[2]) : 0;  // larger instances
  bool control = argc > 3 && atoi(argv[3]) != 0;  // omit the propagator
  std::mt19937 rng(12345);
  int failures = 0, infeasible = 0;
  long total_calls = 0;
  for (int t = 0; t < trials; ++t) {
    Instance in;
    in.n = 2 + rng() % (3 + extra_cols);
    in.d = 2 + rng() % 4;
    in.bounds_mode = t % 2 == 1;
    in.explained = t % 4 >= 2;
    for (int j = 0; j < in.n; ++j) in.cost.push_back((int)(rng() % 21) - 10);
    int m = rng() % 3;
    for (int r = 0; r < m; ++r) {
      std::vector<double> row;
      double s = 0;
      for (int j = 0; j < in.n; ++j) { row.push_back((int)(rng() % 7) - 2); s += row.back(); }
      in.rows.push_back(row);
      in.rhs.push_back((int)(rng() % (in.n * in.d + 1)));
    }
    // Forbid a random fraction of all assignments, sometimes nearly all.
    double frac = (rng() % 100) / 100.0;
    std::vector<int> lo(in.n, 0), hi(in.n, in.d);
    enumerate(in.n, lo, hi, [&](const std::vector<int>& x) {
      if ((rng() % 1000) / 1000.0 < frac) in.forbidden.insert(x);
    });

    // Brute force (minimise).
    double best = INFINITY;
    enumerate(in.n, lo, hi, [&](const std::vector<int>& x) {
      if (!allowed(in, x) || !rows_ok(in, x)) return;
      double c = 0;
      for (int j = 0; j < in.n; ++j) c += in.cost[j] * x[j];
      best = std::min(best, c);
    });

    void* h = Highs_create();
    Highs_setBoolOptionValue(h, "output_flag", 0);
    Highs_setStringOptionValue(h, "parallel", t % 3 == 0 ? "on" : "off");
    std::vector<double> clo(in.n, 0), cup(in.n, in.d);
    Highs_addCols(h, in.n, in.cost.data(), clo.data(), cup.data(), 0, nullptr, nullptr, nullptr);
    std::vector<HighsInt> integrality(in.n, kHighsVarTypeInteger);
    Highs_changeColsIntegralityByRange(h, 0, in.n - 1, integrality.data());
    std::vector<HighsInt> idx(in.n);
    for (int j = 0; j < in.n; ++j) idx[j] = j;
    for (size_t r = 0; r < in.rows.size(); ++r)
      Highs_addRow(h, -Highs_getInfinity(h), in.rhs[r], in.n, idx.data(), in.rows[r].data());
    // With reasons, every bound depends on every bound.
    std::vector<HighsInt> reason_start(2 * in.n + 1), reason_index;
    for (int r = 0; r < 2 * in.n; ++r) {
      reason_start[r] = (HighsInt)reason_index.size();
      for (int q = 0; q < 2 * in.n; ++q) reason_index.push_back(q);
    }
    reason_start[2 * in.n] = (HighsInt)reason_index.size();
    if (!control &&
        Highs_addUserPropagator(h, in.n, idx.data(), in.explained ? reason_start.data() : nullptr,
                                reason_index.data(), propagate, &in) != kHighsStatusOk) {
      printf("addUserPropagator failed\n");
      return 2;
    }
    Highs_run(h);
    HighsInt status = Highs_getModelStatus(h);
    bool ok;
    if (best == INFINITY) {
      ++infeasible;
      ok = status == kHighsModelStatusInfeasible;
    } else {
      std::vector<double> x(in.n);
      Highs_getSolution(h, x.data(), nullptr, nullptr, nullptr);
      std::vector<int> xi(in.n);
      for (int j = 0; j < in.n; ++j) xi[j] = (int)std::lround(x[j]);
      double obj = Highs_getObjectiveValue(h);
      ok = status == kHighsModelStatusOptimal && std::fabs(obj - best) < 1e-6 &&
           allowed(in, xi) && rows_ok(in, xi);
      if (!ok && !control) printf("  objective %g (expected %g), allowed %d\n", obj, best, (int)allowed(in, xi));
    }
    if (!ok) {
      ++failures;
      if (!control) printf("trial %d FAILED: n=%d d=%d mode=%s status=%d expected %s\n", t, in.n, in.d,
             in.bounds_mode ? (in.explained ? "bounds+reasons" : "bounds")
                            : (in.explained ? "check+reasons" : "check"),
             (int)status,
             best == INFINITY ? "infeasible" : "optimal");
    }
    total_calls += in.calls;
    Highs_destroy(h);
  }
  printf("%d trials, %d infeasible, %d failures, %ld propagator calls\n", trials, infeasible,
         failures, total_calls);
  return failures == 0 ? 0 : 1;
}
