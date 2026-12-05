// A generic LP-relaxation bounds propagator backed by HiGHS.
//
// The blackbox sees the variables [z, x_1, ..., x_n], as [lb, ub] pairs (the
// views of ../../common/blackbox/bounds.hpp index them): an integer objective
// variable z and n integer columns x. fzn_init receives a linear system over x
// and an objective c.x, all with integer coefficients:
//
//   max (or min) c.x   subject to   a_i.x <= / >= / = b_i,   lb_j <= x_j <= ub_j
//
// The model must make z equal to c.x (or z <= c.x when maximising, z >= c.x
// when minimising). Internally everything is a maximisation: for a
// minimisation, c and z are negated.
//
// Each call takes the current bounds, solves the LP relaxation over them and
//   1. fails when the LP is infeasible (proved by an exactly checked Farkas
//      certificate), or when the LP bound is below the incumbent;
//   2. caps z by the LP bound, rounded down (up when minimising);
//   3. with reduced-cost fixing on, tightens every x_j against the incumbent
//      bound of z (lb(z) when maximising, ub(z) when minimising), which
//      branch and bound raises after each solution.
//
// Safety. The LP solver's numbers are never trusted directly. The row duals
// y it returns are rounded to dyadic rationals Y_i / 2^k with the right sign
// (y_i >= 0 on <= rows, y_i <= 0 on >= rows, free on = rows) and everything
// after that is exact integer arithmetic (128-bit, overflow checked):
//
//   D_j = 2^k c_j - sum_i a_ij Y_i                 (scaled reduced costs)
//   B   = sum_i Y_i b_i + sum_j max(D_j lb_j, D_j ub_j)
//
// For every x in the box that satisfies the rows, 2^k c.x = Y.Ax + D.x
// <= Y.b + D.x <= B (weak duality), whatever y the solver returned. So B / 2^k
// is a valid upper bound on c.x, and fixing x_j against it is valid for the
// integer problem: moving x_j away from its best bound by t costs at least
// |D_j| t, so t <= (B - 2^k lb(z)) / |D_j|. A poor y only weakens the bound.
// This is the Neumaier-Shcherbina safe-bound idea, done with exact integers
// instead of interval arithmetic.
//
// Purity. The output depends only on the input bounds and the instance data:
// every call solves from scratch (cold) or from the root basis computed once
// in init (warm), with a fresh solver state each time. HiGHS is
// deterministic with one thread and no time limit.
#pragma once

#include <Highs.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace lpbb {

using i64 = std::int64_t;
using i128 = __int128;

enum class Start { kCold, kWarm };

struct Options {
  bool rcf = true;         // reduced-cost fixing on top of the bound
  Start start = Start::kWarm;
  bool reuse = false;      // keep one Highs object and clear it between calls
  int scale_bits = 20;     // dyadic rounding of the duals: Y = round(y * 2^k)
  bool presolve = false;
};

struct Data {
  int n = 0;
  int m = 0;
  bool maximise = true;          // sense of the model's objective
  std::vector<i64> c;            // internal (maximisation) objective
  std::vector<char> sense;       // 'L', 'G' or 'E' per row
  std::vector<i64> rhs;
  std::vector<int> row_start;    // CSR, m + 1 entries
  std::vector<int> col_index;    // 0-based
  std::vector<i64> coef;
  std::vector<i64> root_lb, root_ub;
  Options options;
  HighsLp lp;                    // template, with root bounds
  HighsBasis root_basis;
  bool has_root_basis = false;

  // The variables of a call, by position: z, then x_1, ..., x_n.
  std::size_t objective_var() const { return 0; }
  std::size_t column_var(int j) const { return 1 + static_cast<std::size_t>(j); }  // 0-based j
  std::size_t variables() const { return static_cast<std::size_t>(n) + 1; }

  // The bounds of those variables in an Input or an Output.
  template <class View> auto objective(const View& v) const { return v[objective_var()]; }
  template <class View> auto column(const View& v, int j) const { return v[column_var(j)]; }
};

// --------------------------------------------------------------------------
// Parsing

inline std::vector<i64> parse_ints(const std::string& s) {
  std::vector<i64> v;
  if (s.empty()) return v;
  std::stringstream in(s);
  std::string tok;
  while (std::getline(in, tok, ',')) {
    std::size_t pos = 0;
    long long x = std::stoll(tok, &pos);
    while (pos < tok.size() && std::isspace(static_cast<unsigned char>(tok[pos]))) ++pos;
    if (pos != tok.size()) throw std::invalid_argument("lp_bb: bad integer '" + tok + "'");
    v.push_back(x);
  }
  return v;
}

inline Options parse_options(const std::string& s) {
  Options o;
  std::stringstream in(s);
  std::string tok;
  while (std::getline(in, tok, ',')) {
    if (tok.empty()) continue;
    if (tok == "rcf") o.rcf = true;
    else if (tok == "bound") o.rcf = false;
    else if (tok == "warm") o.start = Start::kWarm;
    else if (tok == "cold") o.start = Start::kCold;
    else if (tok == "reuse") o.reuse = true;
    else if (tok == "fresh") o.reuse = false;
    else if (tok == "presolve") o.presolve = true;
    else if (tok.rfind("scale=", 0) == 0) o.scale_bits = std::stoi(tok.substr(6));
    else throw std::invalid_argument("lp_bb: unknown option '" + tok + "'");
  }
  if (o.scale_bits < 0 || o.scale_bits > 40) throw std::invalid_argument("lp_bb: scale out of range");
  return o;
}

inline void configure(Highs& h, const Options& o) {
  h.setOptionValue("output_flag", false);
  h.setOptionValue("threads", 1);
  // std::string, not a literal: a const char* would pick the bool overload.
  h.setOptionValue("solver", std::string("simplex"));
  h.setOptionValue("presolve", std::string(o.presolve ? "on" : "off"));
  h.setOptionValue("random_seed", 0);
}

// Arguments, all strings (models/lp_bb.mzn builds them):
//   0 n             number of LP columns (blackbox has n + 1 variables)
//   1 sense         "max" or "min"
//   2 objective     n comma-separated integers
//   3 row senses    m characters from L, G, E (empty for m = 0)
//   4 rhs           m integers
//   5 row starts    m + 1 integers (CSR, 0-based)
//   6 columns       nnz integers, 1-based column numbers
//   7 coefficients  nnz integers
//   8 root lb       n integers, the declared lower bounds of x
//   9 root ub       n integers
//  10 options       comma-separated: rcf|bound, warm|cold, reuse|fresh, presolve, scale=k
inline std::shared_ptr<Data> parse_data(const char** args, std::size_t nargs) {
  if (nargs != 11) throw std::invalid_argument("lp_bb: expected 11 arguments");
  auto d = std::make_shared<Data>();
  d->n = std::stoi(args[0]);
  std::string sense = args[1];
  if (sense != "max" && sense != "min") throw std::invalid_argument("lp_bb: sense must be max or min");
  d->maximise = sense == "max";
  d->c = parse_ints(args[2]);
  for (const char* p = args[3]; *p; ++p) {
    if (*p == ',' || *p == ' ') continue;
    if (*p != 'L' && *p != 'G' && *p != 'E') throw std::invalid_argument("lp_bb: bad row sense");
    d->sense.push_back(*p);
  }
  d->m = static_cast<int>(d->sense.size());
  d->rhs = parse_ints(args[4]);
  auto starts = parse_ints(args[5]);
  auto cols = parse_ints(args[6]);
  d->coef = parse_ints(args[7]);
  d->root_lb = parse_ints(args[8]);
  d->root_ub = parse_ints(args[9]);
  d->options = parse_options(args[10]);
  const std::size_t n = static_cast<std::size_t>(d->n);
  const std::size_t m = static_cast<std::size_t>(d->m);
  if (d->n <= 0 || d->c.size() != n || d->rhs.size() != m || starts.size() != m + 1 ||
      cols.size() != d->coef.size() || d->root_lb.size() != n || d->root_ub.size() != n ||
      starts.front() != 0 || static_cast<std::size_t>(starts.back()) != cols.size())
    throw std::invalid_argument("lp_bb: inconsistent sizes");
  for (std::size_t i = 0; i < m; ++i)
    if (starts[i] > starts[i + 1]) throw std::invalid_argument("lp_bb: row starts not monotone");
  for (auto s : starts) d->row_start.push_back(static_cast<int>(s));
  for (auto col : cols) {
    if (col < 1 || col > d->n) throw std::invalid_argument("lp_bb: column out of range");
    d->col_index.push_back(static_cast<int>(col - 1));
  }
  constexpr i64 kLimit = i64{1} << 31;
  for (auto v : d->c) if (std::llabs(v) > kLimit) throw std::invalid_argument("lp_bb: objective too large");
  for (auto v : d->coef) if (std::llabs(v) > kLimit) throw std::invalid_argument("lp_bb: coefficient too large");
  for (auto v : d->rhs) if (std::llabs(v) > (i64{1} << 40)) throw std::invalid_argument("lp_bb: rhs too large");
  if (!d->maximise) for (auto& v : d->c) v = -v;

  // HiGHS model template: maximise c.x over the rows, root bounds.
  HighsLp& lp = d->lp;
  lp.num_col_ = d->n;
  lp.num_row_ = d->m;
  lp.sense_ = ObjSense::kMaximize;
  lp.offset_ = 0;
  for (std::size_t j = 0; j < n; ++j) {
    lp.col_cost_.push_back(static_cast<double>(d->c[j]));
    lp.col_lower_.push_back(static_cast<double>(d->root_lb[j]));
    lp.col_upper_.push_back(static_cast<double>(d->root_ub[j]));
  }
  for (std::size_t i = 0; i < m; ++i) {
    double b = static_cast<double>(d->rhs[i]);
    lp.row_lower_.push_back(d->sense[i] == 'L' ? -kHighsInf : b);
    lp.row_upper_.push_back(d->sense[i] == 'G' ? kHighsInf : b);
  }
  // Column-wise copy of the CSR rows. (HighsSparseMatrix::ensureColwise
  // dropped entries on a hand-built row-wise matrix, so convert here.)
  lp.a_matrix_.format_ = MatrixFormat::kColwise;
  lp.a_matrix_.num_col_ = d->n;
  lp.a_matrix_.num_row_ = d->m;
  std::vector<HighsInt> count(n + 1, 0);
  for (auto col : d->col_index) ++count[col + 1];
  for (std::size_t j = 0; j < n; ++j) count[j + 1] += count[j];
  lp.a_matrix_.start_ = count;
  lp.a_matrix_.index_.assign(d->coef.size(), 0);
  lp.a_matrix_.value_.assign(d->coef.size(), 0.0);
  for (std::size_t i = 0; i < m; ++i)
    for (int p = d->row_start[i]; p < d->row_start[i + 1]; ++p) {
      HighsInt q = count[d->col_index[p]]++;
      lp.a_matrix_.index_[q] = static_cast<HighsInt>(i);
      lp.a_matrix_.value_[q] = static_cast<double>(d->coef[p]);
    }

  if (d->options.start == Start::kWarm) {
    Highs h;
    configure(h, d->options);
    if (h.passModel(lp) == HighsStatus::kOk && h.run() == HighsStatus::kOk &&
        h.getModelStatus() == HighsModelStatus::kOptimal && h.getBasis().valid) {
      d->root_basis = h.getBasis();
      d->has_root_basis = true;
    }
  }
  return d;
}

// --------------------------------------------------------------------------
// Exact arithmetic helpers

inline bool mul(i128 a, i128 b, i128& r) { return !__builtin_mul_overflow(a, b, &r); }
inline bool add(i128 a, i128 b, i128& r) { return !__builtin_add_overflow(a, b, &r); }

inline i128 floor_div(i128 a, i128 b) {  // b > 0
  i128 q = a / b;
  if ((a % b != 0) && (a < 0)) --q;
  return q;
}

// Statistics, per instance (that is, per search thread).
struct Stats {
  long long calls = 0;
  long long lp_solves = 0;
  long long iterations = 0;
  long long failures = 0;       // calls that failed the node
  long long farkas_failures = 0;
  long long bound_tightened = 0;  // calls that moved the z bound
  long long fixings = 0;        // individual x bound changes
  long long unsafe_skips = 0;   // calls returned unchanged (overflow, no duals, ...)
  double lp_seconds = 0;
  double call_seconds = 0;
};

// Result of evaluating a dual vector exactly.
struct DualBound {
  bool ok = false;
  i128 bound = 0;            // B, scaled by 2^k
  std::vector<i128> d;       // D_j, scaled by 2^k
};

// Rounds y to Y = round(y 2^k) with the sign each row allows and evaluates
// the scaled bound B and reduced costs D exactly over the given box.
inline DualBound evaluate_dual(const Data& data, const std::vector<double>& y,
                               const std::vector<i64>& lb, const std::vector<i64>& ub) {
  DualBound r;
  const int n = data.n, m = data.m;
  const double scale = std::ldexp(1.0, data.options.scale_bits);
  std::vector<i128> Y(m);
  for (int i = 0; i < m; ++i) {
    double v = y[i] * scale;
    if (!std::isfinite(v) || std::fabs(v) > 9.0e15) return r;
    i64 q = static_cast<i64>(std::llround(v));
#ifdef LPBB_MUTANT_FLIP_SIGN  // mutation test: the wrong sign convention, unclamped
    q = -q;
#else
    if (data.sense[i] == 'L') q = std::max<i64>(q, 0);
    if (data.sense[i] == 'G') q = std::min<i64>(q, 0);
#endif
    Y[i] = q;
  }
  r.d.assign(n, 0);
  const i128 S = i128{1} << data.options.scale_bits;
  for (int j = 0; j < n; ++j)
    if (!mul(S, data.c[j], r.d[j])) return r;
  i128 B = 0;
  for (int i = 0; i < m; ++i) {
    if (Y[i] == 0) continue;
    i128 t;
    if (!mul(Y[i], data.rhs[i], t) || !add(B, t, B)) return r;
    for (int p = data.row_start[i]; p < data.row_start[i + 1]; ++p) {
      int j = data.col_index[p];
      if (!mul(Y[i], data.coef[p], t) || !add(r.d[j], -t, r.d[j])) return r;
    }
  }
  for (int j = 0; j < n; ++j) {
    i128 t;
    if (!mul(r.d[j], r.d[j] >= 0 ? ub[j] : lb[j], t) || !add(B, t, B)) return r;
  }
  r.bound = B;
  r.ok = true;
  return r;
}

// Checks a Farkas certificate exactly: Y with the allowed signs such that
// min over the box of (Y A) x exceeds Y b, so no x in the box satisfies the
// rows. Tries the ray and its negation (the sign convention does not matter).
inline bool certify_infeasible(const Data& data, const std::vector<double>& ray,
                               const std::vector<i64>& lb, const std::vector<i64>& ub) {
  const int n = data.n, m = data.m;
  double maxabs = 0;
  for (double v : ray) maxabs = std::max(maxabs, std::fabs(v));
  if (!(maxabs > 0) || !std::isfinite(maxabs)) return false;
  for (int sign : {1, -1}) {
    // Normalise so the largest entry is 2^k.
    const double scale = std::ldexp(1.0, data.options.scale_bits) / maxabs;
    std::vector<i128> Y(m);
    for (int i = 0; i < m; ++i) {
      i64 q = static_cast<i64>(std::llround(sign * ray[i] * scale));
      if (data.sense[i] == 'L') q = std::max<i64>(q, 0);
      if (data.sense[i] == 'G') q = std::min<i64>(q, 0);
      Y[i] = q;
    }
    std::vector<i128> g(n, 0);
    i128 yb = 0;
    bool ok = true;
    for (int i = 0; i < m && ok; ++i) {
      if (Y[i] == 0) continue;
      i128 t;
      ok = mul(Y[i], data.rhs[i], t) && add(yb, t, yb);
      for (int p = data.row_start[i]; ok && p < data.row_start[i + 1]; ++p) {
        int j = data.col_index[p];
        ok = mul(Y[i], data.coef[p], t) && add(g[j], t, g[j]);
      }
    }
    // Y A x <= Y b holds for every feasible x (by the signs of Y);
    // infeasible if even the minimum of Y A x over the box exceeds Y b.
    i128 lo = 0;
    for (int j = 0; j < n && ok; ++j) {
      i128 t;
      ok = mul(g[j], g[j] >= 0 ? lb[j] : ub[j], t) && add(lo, t, lo);
    }
    if (ok && lo > yb) return true;
  }
  return false;
}

// --------------------------------------------------------------------------
// The propagator

struct Solver {
  std::shared_ptr<const Data> data;
  std::unique_ptr<Highs> highs;  // only with options.reuse
  Stats stats;
  explicit Solver(std::shared_ptr<const Data> d) : data(std::move(d)) {}
};

// in and out hold the Data::variables() variables [z, x_1, ..., x_n]. Returns
// false when the call left the bounds unchanged for a reason other than
// "nothing to prune".
inline bool propagate(Solver& s, const blackbox::Input& in, const blackbox::Output& out) {
  using clock = std::chrono::steady_clock;
  const auto t0 = clock::now();
  const Data& d = *s.data;
  const int n = d.n;
  ++s.stats.calls;
  out.copy_from(in);
  constexpr i64 kLimit = i64{1} << 40;
  auto unsafe = [](i64 v) { return v > kLimit || v < -kLimit; };
  for (std::size_t x = 0; x < d.variables(); ++x)
    if (unsafe(in[x].lb()) || unsafe(in[x].ub())) { ++s.stats.unsafe_skips; return false; }
  // Internal maximisation: zlo is the incumbent bound, zhi the cap.
  const blackbox::Bounds z = d.objective(in);
  const i64 zlo = d.maximise ? z.lb() : -z.ub();
  const i64 zhi = d.maximise ? z.ub() : -z.lb();
  std::vector<i64> lb(n), ub(n);
  for (int j = 0; j < n; ++j) {
    lb[j] = d.column(in, j).lb();
    ub[j] = d.column(in, j).ub();
    if (lb[j] > ub[j]) return true;  // already failed; nothing to add
  }
  blackbox::MutableBounds z_out = d.objective(out);
  auto fail = [&]() {
    ++s.stats.failures;
    if (d.maximise) z_out.set_ub(z_out.lb() - 1); else z_out.set_lb(z_out.ub() + 1);
  };

  // Solve the LP over the current box.
  std::unique_ptr<Highs> local;
  Highs* h;
  if (d.options.reuse) {
    if (!s.highs) {
      s.highs = std::make_unique<Highs>();
      configure(*s.highs, d.options);
      s.highs->passModel(d.lp);
    }
    h = s.highs.get();
    h->clearSolver();
  } else {
    local = std::make_unique<Highs>();
    h = local.get();
    configure(*h, d.options);
  }
  std::vector<double> cl(n), cu(n);
  for (int j = 0; j < n; ++j) { cl[j] = static_cast<double>(lb[j]); cu[j] = static_cast<double>(ub[j]); }
  if (d.options.reuse) {
    h->changeColsBounds(0, n - 1, cl.data(), cu.data());
  } else {
    HighsLp lp = d.lp;
    lp.col_lower_ = cl;
    lp.col_upper_ = cu;
    h->passModel(std::move(lp));
  }
  if (d.options.start == Start::kWarm && d.has_root_basis) h->setBasis(d.root_basis);
  const auto t1 = clock::now();
  HighsStatus run_status = h->run();
  s.stats.lp_seconds += std::chrono::duration<double>(clock::now() - t1).count();
  ++s.stats.lp_solves;
  s.stats.iterations += h->getInfo().simplex_iteration_count;
  const HighsModelStatus status = h->getModelStatus();
  bool changed_ok = true;

  if (run_status != HighsStatus::kError && status == HighsModelStatus::kInfeasible) {
    bool has_ray = false;
    std::vector<double> ray(d.m, 0.0);
    if (d.m > 0 && h->getDualRay(has_ray, ray.data()) == HighsStatus::kOk && has_ray &&
        certify_infeasible(d, ray, lb, ub)) {
      ++s.stats.farkas_failures;
      fail();
    } else {
      ++s.stats.unsafe_skips;
      changed_ok = false;
    }
  } else if (run_status != HighsStatus::kError && h->getSolution().dual_valid) {
    const HighsSolution& sol = h->getSolution();
    // HiGHS reports row duals for a maximisation with the sign that makes
    // c - A^T y the column duals; on a <= row at its upper bound y >= 0.
    DualBound db = evaluate_dual(d, sol.row_dual, lb, ub);
    if (std::getenv("LP_BB_DEBUG")) {
      std::fprintf(stderr, "status=%d ok=%d B/S=%g obj=%g y=", (int)status, db.ok,
                   (double)db.bound / std::ldexp(1.0, d.options.scale_bits), h->getInfo().objective_function_value);
      for (double v : sol.row_dual) std::fprintf(stderr, "%g ", v);
      std::fprintf(stderr, "\n");
    }
    if (!db.ok) {
      ++s.stats.unsafe_skips;
      changed_ok = false;
    } else {
      const i128 S = i128{1} << d.options.scale_bits;
      const i128 cap = floor_div(db.bound, S);
      if (cap < zlo) {
        fail();
      } else {
        if (cap < zhi) {
          ++s.stats.bound_tightened;
          if (d.maximise) z_out.set_ub(static_cast<i64>(cap));
          else z_out.set_lb(-static_cast<i64>(cap));
        }
        if (d.options.rcf) {
          i128 zS;
          i128 slack;
          if (mul(zlo, S, zS) && add(db.bound, -zS, slack) && slack >= 0) {
            for (int j = 0; j < n; ++j) {
              const i128 dj = db.d[j];
              if (dj == 0 || lb[j] == ub[j]) continue;
#ifndef LPBB_MUTANT_OFF_BY_ONE  // mutation test: one step too far must be caught
              const i128 range = slack / (dj > 0 ? dj : -dj);  // floor, both >= 0
#else
              const i128 range = (slack - 1) / (dj > 0 ? dj : -dj);
#endif
              if (range >= static_cast<i128>(ub[j]) - lb[j]) continue;
              if (dj > 0) d.column(out, j).set_lb(ub[j] - static_cast<i64>(range));
              else d.column(out, j).set_ub(lb[j] + static_cast<i64>(range));
              ++s.stats.fixings;
            }
          }
        }
      }
    }
  } else {
    ++s.stats.unsafe_skips;
    changed_ok = false;
  }
  s.stats.call_seconds += std::chrono::duration<double>(clock::now() - t0).count();
  return changed_ok;
}

}  // namespace lpbb
