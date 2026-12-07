// Tests of the general LP-relaxation propagator (../lp_relax_core.hpp) and
// its entry points (../lp_relax.cpp, included here).
//
// Suites, each with a fixed seed:
//   brute    random small integer programs with linked and internal columns,
//            internal columns with infinite static bounds (defined by an
//            equality row, or bounded on one side by a row, so that FBBT has
//            something to recover), objectives that are either c.x or a
//            single column defined by an equality row (sometimes through a
//            chain, sometimes also in a cut row, sometimes linked), max, min
//            and sat. Soundness against every integer point (enumerated over
//            all columns): every point that satisfies the rows and the static
//            bounds, lies in the box and meets the incumbent bounds survives
//            every output bound. Strength: the cap is the presolved LP's
//            optimum rounded (for k >= 20). Purity: a fresh object gives the
//            reused object's output, and the boxes replayed in reverse order
//            give the same outputs.
//   planted  continuous internal columns, where enumeration is impossible: a
//            planted point with rational coordinates satisfies every row; it
//            must survive whenever it lies in the box and meets the incumbent.
//   lp_bb    differential against lp_bb (../../../lp-relaxation/blackboxes/
//            lp_core.hpp) on instances both formats express (all columns
//            linked, finite bounds, direct objective, no substitution):
//            identical outputs call by call; the cap equals the LP optimum
//            rounded for k >= 20.
//   hand     hand-written substitution cases (an objective column defined by
//            an equality row that also appears in a cut row; a substituted
//            linked column; a chain; a fully substituted LP) checked against
//            brute force on every sub-box.
//   parse    malformed arguments throw, fzn_init returns nullptr, and
//            fzn_blackbox with a null instance or wrong sizes copies the
//            bounds.
// The mutants (LPRELAX_MUTANT_*) must make this test report unsound calls.
#include "lp_relax.cpp"

#include <cstdio>
#include <functional>
#include <random>
#include <string>
#include <vector>

#include "../../../lp-relaxation/blackboxes/lp_core.hpp"

using lprelax::i128;
using lprelax::i64;
using lprelax::kNegInf;
using lprelax::kPosInf;

namespace {

struct Count {
  const char* name;
  long long instances = 0, calls = 0, unsound = 0, impure = 0, mismatch = 0, weak = 0, skips = 0;
  long long failures = 0, fixings = 0, tightened = 0, substituted = 0, repairs = 0, checked = 0;
  long long fbbt = 0, other_errors = 0, static_infeasible = 0;
  long long skips_farkas = 0, skips_infinite = 0, skips_other = 0;
  void add_skips(const lprelax::Stats& before, const lprelax::Stats& after) {
    skips_farkas += after.skips_farkas - before.skips_farkas;
    skips_infinite += after.skips_infinite - before.skips_infinite;
    skips_other += after.skips_other - before.skips_other;
  }
};

std::mt19937_64 rng(20261207);
i64 uni(i64 a, i64 b) { return std::uniform_int_distribution<i64>(a, b)(rng); }

std::string join(const std::vector<i64>& v) {
  std::string s;
  for (std::size_t i = 0; i < v.size(); ++i) s += (i ? "," : "") + std::to_string(v[i]);
  return s;
}

// An instance in the lp_relax/1 format, built column by column.
struct Inst {
  std::string sense = "max";
  std::vector<i64> lo, hi;  // kNegInf / kPosInf for infinite
  std::string kinds;
  std::vector<i64> c;  // dense, in the model's sense
  i64 offset = 0;
  std::vector<char> rs;
  std::vector<i64> rhs;
  std::vector<std::vector<std::pair<int, i64>>> rows;  // sparse, columns in any order
  std::vector<int> links;  // 0-based columns
  // For enumeration: a range per column that contains every value a point
  // can take, and the defining row of a column fixed by earlier ones.
  std::vector<i64> elo, ehi;
  std::vector<int> def;

  int n() const { return static_cast<int>(lo.size()); }
  int add_col(char kind, i64 l, i64 h, i64 el, i64 eh, int d = -1) {
    lo.push_back(l); hi.push_back(h); kinds.push_back(kind); c.push_back(0);
    elo.push_back(el); ehi.push_back(eh); def.push_back(d);
    return n() - 1;
  }
  int add_row(char s, std::vector<std::pair<int, i64>> e, i64 b) {
    rs.push_back(s); rhs.push_back(b); rows.push_back(std::move(e));
    return static_cast<int>(rows.size()) - 1;
  }
  // With split, some coefficients are given as two entries of the same
  // column, which parsing must merge.
  std::vector<std::string> args(const std::string& options, bool split = false) const {
    std::vector<i64> lb, ub, starts{0}, cols, coef, obj_unused;
    std::string slb, sub, obj;
    for (int j = 0; j < n(); ++j) {
      slb += (j ? "," : "") + (lo[j] == kNegInf ? std::string("-inf") : std::to_string(lo[j]));
      sub += (j ? "," : "") + (hi[j] == kPosInf ? std::string("inf") : std::to_string(hi[j]));
      if (c[j] != 0) obj += (obj.empty() ? "" : ",") + std::to_string(j + 1) + ":" + std::to_string(c[j]);
    }
    for (const auto& r : rows) {
      for (const auto& [j, a] : r) {
        if (split && a != 0 && uni(0, 3) == 0) {
          cols.push_back(j + 1); coef.push_back(a - 1);
          cols.push_back(j + 1); coef.push_back(1);
        } else {
          cols.push_back(j + 1); coef.push_back(a);
        }
      }
      starts.push_back(static_cast<i64>(cols.size()));
    }
    std::vector<i64> l1;
    for (int j : links) l1.push_back(j + 1);
    return {"lp_relax/1", options, sense, std::to_string(n()), slb, sub, kinds, obj, std::to_string(offset),
            std::string(rs.begin(), rs.end()), join(rhs), join(starts), join(cols), join(coef), join(l1)};
  }
  std::shared_ptr<lprelax::Data> build(const std::string& options, bool split = false) const {
    auto s = args(options, split);
    std::vector<const char*> a;
    for (auto& x : s) a.push_back(x.c_str());
    return lprelax::parse_data(a.data(), a.size());
  }
  // Exact activity of row i at the point X / Q.
  i128 activity_q(int i, const std::vector<i64>& X) const {
    i128 act = 0;
    for (const auto& [j, a] : rows[i]) act += i128{a} * X[j];
    return act;
  }
  bool feasible_q(const std::vector<i64>& X, i64 Q) const {
    for (int j = 0; j < n(); ++j) {
      if (lo[j] != kNegInf && X[j] < i128{lo[j]} * Q) return false;
      if (hi[j] != kPosInf && X[j] > i128{hi[j]} * Q) return false;
    }
    for (std::size_t i = 0; i < rows.size(); ++i) {
      i128 act = activity_q(static_cast<int>(i), X), b = i128{rhs[i]} * Q;
      if (rs[i] == 'L' ? act > b : rs[i] == 'G' ? act < b : act != b) return false;
    }
    return true;
  }
  i128 objective_q(const std::vector<i64>& X) const {  // Q * (c.x), without offset
    i128 v = 0;
    for (int j = 0; j < n(); ++j) v += i128{c[j]} * X[j];
    return v;
  }
};

// Every integer point that satisfies the rows and the static bounds.
std::vector<std::vector<i64>> enumerate(const Inst& p) {
  const int N = p.n();
  std::vector<int> last(p.rows.size(), -1);
  for (std::size_t i = 0; i < p.rows.size(); ++i)
    for (const auto& [j, a] : p.rows[i]) last[i] = std::max(last[i], j);
  std::vector<std::vector<int>> rows_ending(N);
  for (std::size_t i = 0; i < p.rows.size(); ++i)
    if (last[i] >= 0) rows_ending[last[i]].push_back(static_cast<int>(i));
  std::vector<std::vector<i64>> pts;
  std::vector<i64> x(N, 0);
  auto row_ok = [&](int i) {
    i128 act = p.activity_q(i, x);
    return p.rs[i] == 'L' ? act <= p.rhs[i] : p.rs[i] == 'G' ? act >= p.rhs[i] : act == p.rhs[i];
  };
  for (std::size_t i = 0; i < p.rows.size(); ++i)
    if (last[i] < 0 && !row_ok(static_cast<int>(i))) return pts;  // an empty row that fails
  std::function<void(int)> rec = [&](int j) {
    if (j == N) { pts.push_back(x); return; }
    auto place = [&](i64 v) {
      if (p.lo[j] != kNegInf && v < p.lo[j]) return;
      if (p.hi[j] != kPosInf && v > p.hi[j]) return;
      x[j] = v;
      for (int i : rows_ending[j])
        if (!row_ok(i)) return;
      rec(j + 1);
    };
    if (p.def[j] >= 0) {
      const auto& r = p.rows[p.def[j]];
      i128 rest = 0;
      i64 s = 0;
      for (const auto& [k, a] : r) {
        if (k == j) s += a;
        else rest += i128{a} * x[k];
      }
      // s x_j + rest = rhs with s = +-1 (checked by the generator).
      place(static_cast<i64>(s * (p.rhs[p.def[j]] - rest)));
    } else {
      for (i64 v = p.elo[j]; v <= p.ehi[j]; ++v) place(v);
    }
  };
  rec(0);
  return pts;
}

// Interval of sum a_i x_i over the enumeration ranges.
std::pair<i64, i64> interval(const Inst& p, const std::vector<std::pair<int, i64>>& e) {
  i64 lo = 0, hi = 0;
  for (const auto& [j, a] : e) {
    lo += std::min(a * p.elo[j], a * p.ehi[j]);
    hi += std::max(a * p.elo[j], a * p.ehi[j]);
  }
  return {lo, hi};
}

std::vector<std::pair<int, i64>> random_terms(int upto, int count, i64 amax) {
  std::vector<int> cols;
  for (int j = 0; j < upto; ++j) cols.push_back(j);
  std::shuffle(cols.begin(), cols.end(), rng);
  std::vector<std::pair<int, i64>> e;
  for (int t = 0; t < count && t < upto; ++t) {
    i64 a = 0;
    while (a == 0) a = uni(-amax, amax);
    e.emplace_back(cols[t], a);
  }
  return e;
}

i64 pm1() { return uni(0, 1) ? 1 : -1; }

// Static bounds around a range [rl, rh]: infinite or finite on each side.
std::pair<i64, i64> static_around(i64 rl, i64 rh, int mode) {
  i64 l = rl + uni(-1, 1), h = rh + uni(-1, 1);
  if (l > h) std::swap(l, h);
  return {mode & 1 ? l : kNegInf, mode & 2 ? h : kPosInf};
}

// ---------------------------------------------------------------------------
// The brute-force suite

Inst gen_integer() {
  for (;;) {
    Inst p;
    const int sk = static_cast<int>(uni(0, 9));
    p.sense = sk < 4 ? "max" : sk < 8 ? "min" : "sat";
    std::vector<i64> w;  // a witness point, to place random rows
    const int nb = static_cast<int>(uni(1, 4));
    for (int b = 0; b < nb; ++b) {
      i64 l = uni(-2, 1), h = l + uni(0, 3);
      p.add_col('I', l, h, l, h);
      w.push_back(uni(l, h));
    }
    int naux = static_cast<int>(uni(0, 2));
    if (nb == 1 && naux == 0) naux = 1;
    std::vector<int> defined;
    for (int k = 0; k < naux; ++k) {
      const int upto = p.n();
      auto e = random_terms(upto, static_cast<int>(uni(1, 2)), 2);
      auto [emin, emax] = interval(p, e);
      i64 ew = 0;
      for (auto& [j, a] : e) ew += a * w[j];
      const int type = static_cast<int>(uni(0, 2));
      if (type == 0) {  // s w - e = b, so w = s (b + e)
        const i64 s = pm1(), b = uni(-2, 2);
        const i64 rl = s > 0 ? b + emin : -(b + emax), rh = s > 0 ? b + emax : -(b + emin);
        auto [l, h] = static_around(rl, rh, static_cast<int>(uni(0, 3)));
        const int j = p.add_col('I', l, h, rl, rh);
        std::vector<std::pair<int, i64>> row{{j, s}};
        for (auto& [i, a] : e) row.emplace_back(i, -a);
        p.def[j] = p.add_row('E', row, b);
        w.push_back(s * (b + ew));
        defined.push_back(j);
      } else if (type == 1) {  // w - e <= b, w >= l
        const i64 b = uni(-1, 3), l = uni(-3, 0);
        const int j = p.add_col('I', l, kPosInf, l, b + emax);
        std::vector<std::pair<int, i64>> row{{j, 1}};
        for (auto& [i, a] : e) row.emplace_back(i, -a);
        p.add_row('L', row, b);
        w.push_back(std::max(l, b + ew - uni(0, 1)));
      } else {  // w - e >= b, w <= h
        const i64 b = uni(-3, 1), h = uni(0, 3);
        const int j = p.add_col('I', kNegInf, h, b + emin, h);
        std::vector<std::pair<int, i64>> row{{j, 1}};
        for (auto& [i, a] : e) row.emplace_back(i, -a);
        p.add_row('G', row, b);
        w.push_back(std::min(h, b + ew + uni(0, 1)));
      }
    }
    int obj_col = -1;
    if (p.sense != "sat") {
      p.offset = uni(-5, 5);
      if (uni(0, 2) == 0) {  // direct objective
        for (int j = 0; j < p.n(); ++j) p.c[j] = uni(0, 3) == 0 ? 0 : uni(-4, 5);
      } else {  // a single objective column, defined by an equality row
        const i64 s = pm1(), b = uni(-3, 3);
        std::vector<std::pair<int, i64>> e;
        if (!defined.empty() && uni(0, 1) == 0) {
          // A chain: o defined by +-w, w defined by its own row.
          e.emplace_back(defined[uni(0, defined.size() - 1)], pm1());
        } else {
          e = random_terms(p.n(), static_cast<int>(uni(1, p.n())), 4);
        }
        auto [emin, emax] = interval(p, e);
        const i64 rl = s > 0 ? b + emin : -(b + emax), rh = s > 0 ? b + emax : -(b + emin);
        auto [l, h] = static_around(rl, rh, uni(0, 2) == 0 ? static_cast<int>(uni(1, 3)) : 0);
        obj_col = p.add_col('I', l, h, rl, rh);
        std::vector<std::pair<int, i64>> row{{obj_col, s}};
        i64 ew = 0;
        for (auto& [i, a] : e) { row.emplace_back(i, -a); ew += a * w[i]; }
        p.def[obj_col] = p.add_row('E', row, b);
        w.push_back(s * (b + ew));
        static const i64 co[] = {-3, -2, -1, 1, 2, 3};
        p.c[obj_col] = co[uni(0, 5)];
        if (uni(0, 1) == 0) {  // a cut row on the objective column, S o - D.x <= R
          const i64 S = uni(1, 3);
          auto d = random_terms(obj_col, static_cast<int>(uni(1, obj_col)), 4);
          std::vector<std::pair<int, i64>> cut{{obj_col, S}};
          i64 act = S * w[obj_col];
          for (auto& [i, a] : d) { cut.emplace_back(i, -a); act -= a * w[i]; }
          p.add_row('L', cut, act + uni(0, 2));
        }
        if (uni(0, 3) == 0) {  // a second, longer equality row on o
          std::vector<std::pair<int, i64>> row2{{obj_col, pm1()}};
          for (auto& t : random_terms(obj_col, static_cast<int>(uni(1, obj_col)), 3)) row2.push_back(t);
          i64 act = 0;
          for (auto& [i, a] : row2) act += a * w[i];
          p.add_row('E', row2, act);
        }
      }
    }
    // Random rows of mixed senses over every column, placed at the witness.
    const int extra = static_cast<int>(uni(0, 3));
    for (int r = 0; r < extra; ++r) {
      std::vector<std::pair<int, i64>> row;
      i64 act = 0;
      for (int j = 0; j < p.n(); ++j)
        if (uni(0, 1)) {
          i64 a = uni(-3, 3);
          if (a == 0) continue;
          row.emplace_back(j, a);
          act += a * w[j];
        }
      const int s = static_cast<int>(uni(0, 4));
      const char sense = s <= 2 ? 'L' : s == 3 ? 'G' : 'E';
      p.add_row(sense, row, act + (sense == 'E' ? 0 : sense == 'L' ? uni(-1, 3) : uni(-3, 1)));
    }
    // Links: most base columns, some internal ones, sometimes the objective column.
    for (int j = 0; j < p.n(); ++j) {
      const bool base = j < nb;
      if (j == obj_col ? uni(0, 3) == 0 : base ? uni(0, 2) != 0 : uni(0, 3) == 0) p.links.push_back(j);
    }
    std::shuffle(p.links.begin(), p.links.end(), rng);
    // Keep the enumeration small.
    double size = 1;
    for (int j = 0; j < p.n(); ++j)
      if (p.def[j] < 0) size *= static_cast<double>(std::max<i64>(1, p.ehi[j] - p.elo[j] + 1));
    if (size <= 4000) return p;
  }
}

double lp_optimum(const lprelax::Data& d, const std::vector<i64>& lb, const std::vector<i64>& ub,
                  HighsModelStatus& status) {
  Highs h;
  h.setOptionValue("output_flag", false);
  HighsLp lp = d.lp;
  for (int j = 0; j < d.n; ++j) {
    lp.col_lower_[j] = lb[j] == kNegInf ? -kHighsInf : static_cast<double>(lb[j]);
    lp.col_upper_[j] = ub[j] == kPosInf ? kHighsInf : static_cast<double>(ub[j]);
  }
  h.passModel(lp);
  h.run();
  status = h.getModelStatus();
  return h.getInfo().objective_function_value;
}

// The box of the presolved LP for an input, as the propagator builds it.
void presolved_box(const lprelax::Data& d, const std::vector<i64>& in, std::vector<i64>& lb, std::vector<i64>& ub) {
  lb = d.lo;
  ub = d.hi;
  for (int j = 0; j < d.n; ++j) {
    const int l = d.col_link[j];
    if (l < 0) continue;
    const i64 vl = in[2 + 2 * l], vu = in[3 + 2 * l];
    if (lb[j] == kNegInf || vl > lb[j]) lb[j] = vl;
    if (ub[j] == kPosInf || vu < ub[j]) ub[j] = vu;
  }
}

std::vector<i64> call(lprelax::Solver& s, const std::vector<i64>& in, bool* ok = nullptr) {
  std::vector<i64> out(in.size());
  const bool r = lprelax::propagate(s, blackbox::Input(in.data(), in.size()), blackbox::Output(out.data(), out.size()));
  if (ok != nullptr) *ok = r;
  return out;
}

bool failed(const std::vector<i64>& out) {
  for (std::size_t k = 0; k < out.size(); k += 2)
    if (out[k] > out[k + 1]) return true;
  return false;
}

const char* kOptionSets[] = {"",           "rcf,warm,reuse",    "rcf,cold,fresh",  "bound,warm",
                             "bound,cold,fresh", "rcf,warm,scale=4", "rcf,cold,presolve", "rcf,warm,fresh,scale=30"};
int scale_of(const std::string& o) {
  auto p = o.find("scale=");
  return p == std::string::npos ? 20 : std::atoi(o.c_str() + p + 6);
}

// Does the point (scaled by Q) survive the output? obj_q is Q (c.x) + Q offset.
bool survives(const Inst& p, const std::vector<i64>& X, i64 Q, i128 obj_q, const std::vector<i64>& out) {
  if (failed(out)) return false;
  if (p.sense != "sat" && (obj_q < i128{out[0]} * Q || obj_q > i128{out[1]} * Q)) return false;
  if (p.sense == "sat" && (out[0] > 0 || out[1] < 0)) return false;
  for (std::size_t i = 0; i < p.links.size(); ++i) {
    const i64 v = X[p.links[i]];
    if (v < i128{out[2 + 2 * i]} * Q || v > i128{out[3 + 2 * i]} * Q) return false;
  }
  return true;
}
bool in_box(const Inst& p, const std::vector<i64>& X, i64 Q, i128 obj_q, const std::vector<i64>& in) {
  if (p.sense != "sat" && (obj_q < i128{in[0]} * Q || obj_q > i128{in[1]} * Q)) return false;
  for (std::size_t i = 0; i < p.links.size(); ++i) {
    const i64 v = X[p.links[i]];
    if (v < i128{in[2 + 2 * i]} * Q || v > i128{in[3 + 2 * i]} * Q) return false;
  }
  return true;
}

// Runs one call on the solver and on a fresh reference, checks soundness
// against the points, strength against the presolved LP, and purity.
struct Checker {
  Count& cnt;
  const Inst& p;
  const lprelax::Data& data;
  lprelax::Solver& solver;
  lprelax::Solver& reference;
  bool check_strength;
  int trial;
  std::string options;

  std::vector<i64> run(const std::vector<i64>& in, const std::vector<std::vector<i64>>& pts, i64 Q) {
    bool ok = false;
    const lprelax::Stats before = solver.stats;
    std::vector<i64> out = call(solver, in, &ok);
    ++cnt.calls;
    if (solver.stats.unsafe_skips > before.unsafe_skips) ++cnt.skips;
    cnt.add_skips(before, solver.stats);
    if (failed(out)) ++cnt.failures;
    for (std::size_t k = 2; k < out.size(); ++k) cnt.fixings += out[k] != in[k];
    for (const auto& X : pts) {
      const i128 obj = p.objective_q(X) + i128{p.offset} * Q;
      if (p.sense != "sat" && obj % Q != 0) continue;  // z is integer: no CP solution here
      if (!in_box(p, X, Q, obj, in)) continue;
      ++cnt.checked;
      if (!survives(p, X, Q, obj, out)) {
        ++cnt.unsound;
        if (cnt.unsound <= 10)
          std::printf("UNSOUND %s trial %d options '%s' z=[%lld,%lld] -> [%lld,%lld]\n", cnt.name, trial,
                      options.c_str(), (long long)in[0], (long long)in[1], (long long)out[0], (long long)out[1]);
        break;
      }
    }
    if (check_strength && ok && !failed(out) && p.sense != "sat" && scale_of(options) >= 20 && data.n > 0) {
      std::vector<i64> lb, ub;
      presolved_box(data, in, lb, ub);
      HighsModelStatus st;
      const double opt = lp_optimum(data, lb, ub, st);
      if (st == HighsModelStatus::kOptimal) {
        const i64 cap = data.maximise ? out[1] : -out[0];
        const i64 zhi = data.maximise ? in[1] : -in[0];
        const i64 expect = std::min<i64>(zhi, static_cast<i64>(std::floor(opt + 1e-6)) + data.offset);
        if (cap > expect) {
          ++cnt.weak;
          if (std::getenv("LP_TEST_VERBOSE"))
            std::printf("weak %s trial %d options '%s' lp=%.9f offset=%lld cap=%lld expect=%lld\n", cnt.name, trial,
                        options.c_str(), opt, (long long)data.offset, (long long)cap, (long long)expect);
        }
      }
    }
    const std::vector<i64> ref = call(reference, in);
    if (ref != out) {
      ++cnt.impure;
      std::printf("IMPURE (fresh differs from reused) %s trial %d options '%s'\n", cnt.name, trial, options.c_str());
    }
    return out;
  }
};

// z bounds for a call: random, extreme, or next to the best objective among
// the points in the box (where fixing happens).
void pick_z(const Inst& p, std::vector<i64>& in, i128 omin, i128 omax, bool have_best, i128 best) {
  if (p.sense == "sat") { in[0] = 0; in[1] = 0; return; }
  i64 zl = static_cast<i64>(uni(static_cast<i64>(omin) - 2, static_cast<i64>(omax) + 2));
  i64 zu = static_cast<i64>(uni(static_cast<i64>(omin) - 2, static_cast<i64>(omax) + 2));
  if (zl > zu) std::swap(zl, zu);
  if (uni(0, 2) == 0) zl = static_cast<i64>(omin) - 1 - uni(0, 50);
  if (uni(0, 2) == 0) zu = static_cast<i64>(omax) + 1 + uni(0, 50);
  if (have_best && uni(0, 1) == 0) {
    if (p.sense == "max") { zl = static_cast<i64>(best) + uni(-2, 1); zu = static_cast<i64>(omax) + 1; }
    else { zu = static_cast<i64>(best) + uni(-1, 2); zl = static_cast<i64>(omin) - 1; }
  }
  in[0] = zl;
  in[1] = zu;
}

void suite_brute(Count& cnt, int trials) {
  for (int t = 0; t < trials; ++t) {
    const Inst p = gen_integer();
    const std::string opt = kOptionSets[t % 8];
    const bool split = uni(0, 3) == 0;
    auto data = p.build(opt, split);
    lprelax::Solver solver(data);
    lprelax::Solver reference(p.build(opt + ",fresh"));
    ++cnt.instances;
    cnt.substituted += data->substitutions > 0;
    cnt.fbbt += data->fbbt_bounds > 0;
    cnt.static_infeasible += data->static_infeasible;
    const auto pts = enumerate(p);
    i128 omin = 0, omax = 0;
    for (std::size_t k = 0; k < pts.size(); ++k) {
      const i128 o = p.objective_q(pts[k]) + p.offset;
      if (k == 0 || o < omin) omin = o;
      if (k == 0 || o > omax) omax = o;
    }
    Checker chk{cnt, p, *data, solver, reference, true, t, opt};
    std::vector<std::vector<i64>> inputs, outputs;
    for (int box = 0; box < 8; ++box) {
      std::vector<i64> in(2 * (p.links.size() + 1));
      for (std::size_t i = 0; i < p.links.size(); ++i) {
        const int j = p.links[i];
        i64 rl = p.elo[j], rh = p.ehi[j];
        if (rl > rh) std::swap(rl, rh);
        if (uni(0, 5) == 0) { --rl; ++rh; }
        i64 l = uni(rl, rh), h = uni(l, rh);
        if (uni(0, 2) == 0) { l = rl; h = rh; }
        in[2 + 2 * i] = l;
        in[3 + 2 * i] = h;
      }
      bool have = false;
      i128 best = 0;
      for (const auto& X : pts) {
        bool inside = true;
        for (std::size_t i = 0; i < p.links.size(); ++i)
          inside &= X[p.links[i]] >= in[2 + 2 * i] && X[p.links[i]] <= in[3 + 2 * i];
        if (!inside) continue;
        const i128 o = p.objective_q(X) + p.offset;
        if (!have || (p.sense == "max" ? o > best : o < best)) best = o;
        have = true;
      }
      pick_z(p, in, omin, omax, have, best);
      inputs.push_back(in);
      outputs.push_back(chk.run(in, pts, 1));
    }
    for (int box = 7; box >= 0; --box) {
      if (call(solver, inputs[box]) != outputs[box]) {
        ++cnt.impure;
        std::printf("IMPURE (order) brute trial %d options '%s'\n", t, opt.c_str());
      }
    }
    cnt.tightened += solver.stats.bound_tightened;
    cnt.repairs += solver.stats.repairs;
  }
}

// The adaptive back-off (option adapt): each call returns exactly what the
// propagator without it returns, or its input unchanged (a skipped call), and
// unproductive runs of calls do get skipped.
void suite_adapt(Count& cnt, int trials) {
  long long skipped = 0;
  for (int t = 0; t < trials; ++t) {
    const Inst p = gen_integer();
    auto data = p.build("adapt=4");
    if (data->options.adapt_cap != 4) {
      ++cnt.other_errors;
      std::printf("ADAPT option not parsed\n");
      return;
    }
    lprelax::Solver solver(data);
    lprelax::Solver reference(p.build(""));
    ++cnt.instances;
    for (int box = 0; box < 40; ++box) {
      std::vector<i64> in(2 * (p.links.size() + 1));
      for (std::size_t i = 0; i < p.links.size(); ++i) {
        const int j = p.links[i];
        i64 rl = p.elo[j], rh = p.ehi[j];
        if (rl > rh) std::swap(rl, rh);
        // Mostly the full box, where an LP rarely prunes: back-off territory.
        i64 l = rl, h = rh;
        if (uni(0, 3) == 0) { l = uni(rl, rh); h = uni(l, rh); }
        in[2 + 2 * i] = l;
        in[3 + 2 * i] = h;
      }
      if (p.sense == "sat") { in[0] = 0; in[1] = 0; }
      else { in[0] = -1000000; in[1] = 1000000; }
      const std::vector<i64> out = call(solver, in);
      const std::vector<i64> ref = call(reference, in);
      ++cnt.calls;
      if (out != ref && out != in) {
        ++cnt.other_errors;
        if (cnt.other_errors <= 10) std::printf("ADAPT differs from the plain propagator, trial %d\n", t);
      }
    }
    skipped += solver.stats.adapt_skips;
    if (solver.stats.calls != 40 || solver.stats.lp_solves + solver.stats.adapt_skips > 40) {
      ++cnt.other_errors;
      std::printf("ADAPT counts wrong, trial %d\n", t);
    }
  }
  if (skipped == 0) {
    ++cnt.other_errors;
    std::printf("ADAPT never skipped a call\n");
  }
  for (const char* bad : {"adapt=-1", "adapt=x"}) {
    try {
      lprelax::parse_options(bad);
      ++cnt.other_errors;
      std::printf("ADAPT accepted '%s'\n", bad);
    } catch (const std::exception&) {
    }
  }
}

// ---------------------------------------------------------------------------
// The planted suite: continuous internal columns. Coordinates are X / Q.

struct Planted {
  Inst p;
  i64 Q = 1;
  std::vector<i64> X;
};

Planted gen_planted() {
  Planted g;
  Inst& p = g.p;
  const i64 Q = g.Q = uni(1, 4);
  std::vector<i64>& X = g.X;
  const int sk = static_cast<int>(uni(0, 9));
  p.sense = sk < 4 ? "max" : sk < 8 ? "min" : "sat";
  const bool extreme = uni(0, 1) == 0;  // integer values at their bounds
  const int nI = static_cast<int>(uni(1, 3));
  for (int k = 0; k < nI; ++k) {
    i64 l = uni(-3, 0), h = l + uni(0, 4);
    p.add_col('I', l, h, l, h);
    i64 v = extreme ? (uni(0, 1) ? l : h) : uni(l, h);
    X.push_back(Q * v);
  }
  // A continuous column: coefficient on it in an equality row must be a
  // multiple of Q, so that the planted activity stays integral.
  auto coef_for = [&](int j, char sense, i64 amax) {
    i64 a = 0;
    while (a == 0) a = uni(-amax, amax);
    return p.kinds[j] == 'C' && sense == 'E' ? a * Q : a;
  };
  const int nC = static_cast<int>(uni(1, 3));
  for (int k = 0; k < nC; ++k) {
    const int type = static_cast<int>(uni(0, 2));
    if (type == 0) {  // free, finite bounds
      i64 l = uni(-3, 0), h = l + uni(1, 4);
      p.add_col('C', l, h, l, h);
      X.push_back(uni(Q * l, Q * h));
    } else if (type == 1) {  // defined: Q w - sum a x = b over integer columns
      auto e = random_terms(nI, static_cast<int>(uni(1, 2)), 3);
      const i64 b = uni(-3, 3);
      i64 Xw = b;
      for (auto& [i, a] : e) Xw += a * (X[i] / Q);
      i64 l = kNegInf, h = kPosInf;
      if (uni(0, 2) == 0) l = lprelax::floor_div(Xw, Q) - uni(0, 1);
      if (uni(0, 2) == 0) h = lprelax::ceil_div(Xw, Q) + uni(0, 1);
      const int j = p.add_col('C', l, h, 0, 0);
      std::vector<std::pair<int, i64>> row{{j, Q}};
      for (auto& [i, a] : e) row.emplace_back(i, -a);
      p.add_row('E', row, b);
      X.push_back(Xw);
    } else {  // one infinite side, bounded by a row through the point
      const bool upper = uni(0, 1) == 0;
      i64 Xw = uni(-3 * Q, 3 * Q);
      i64 l = upper ? lprelax::floor_div(Xw, Q) - uni(0, 2) : kNegInf;
      i64 h = upper ? kPosInf : lprelax::ceil_div(Xw, Q) + uni(0, 2);
      const int j = p.add_col('C', l, h, 0, 0);
      X.push_back(Xw);
      auto e = random_terms(j, static_cast<int>(uni(1, 2)), 2);
      std::vector<std::pair<int, i64>> row{{j, 1}};
      for (auto& [i, a] : e) row.emplace_back(i, -a);
      i128 act = 0;
      for (auto& [i, a] : row) act += i128{a} * X[i];
      const i64 slack = uni(0, 1);
      p.add_row(upper ? 'L' : 'G', row,
                upper ? static_cast<i64>(lprelax::ceil_div(act, Q)) + slack
                      : static_cast<i64>(lprelax::floor_div(act, Q)) - slack);
    }
  }
  int obj_col = -1;
  if (p.sense != "sat") {
    p.offset = uni(-5, 5);
    if (uni(0, 1) == 0) {  // direct; multiples of Q on continuous columns
      for (int j = 0; j < p.n(); ++j)
        p.c[j] = uni(0, 3) == 0 ? 0 : (p.kinds[j] == 'C' ? Q * uni(-2, 2) : uni(-4, 5));
    } else {  // o - sum c x = b, o integral at the point
      const bool integer = uni(0, 1) == 0;
      std::vector<std::pair<int, i64>> e;
      for (int j = 0; j < p.n(); ++j)
        if (uni(0, 2) != 0) e.emplace_back(j, coef_for(j, 'E', 4));
      const i64 b = uni(-3, 3), s = pm1();
      i128 act = 0;
      for (auto& [i, a] : e) act += i128{a} * X[i];  // Q (sum c x), divisible by Q
      const i64 o = static_cast<i64>(s * (b + act / Q));
      i64 l = uni(0, 2) == 0 ? o - uni(0, 3) : kNegInf;
      i64 h = uni(0, 2) == 0 ? o + uni(0, 3) : kPosInf;
      obj_col = p.add_col(integer ? 'I' : 'C', l, h, 0, 0);
      std::vector<std::pair<int, i64>> row{{obj_col, s}};
      for (auto& [i, a] : e) row.emplace_back(i, -a);
      p.add_row('E', row, b);
      X.push_back(Q * o);
      static const i64 co[] = {-3, -2, -1, 1, 2, 3};
      p.c[obj_col] = co[uni(0, 5)];
      if (uni(0, 1) == 0) {  // a cut row S o - D.x <= R through the point
        const i64 S = uni(1, 3);
        std::vector<std::pair<int, i64>> cut{{obj_col, S}};
        for (auto& t : random_terms(obj_col, static_cast<int>(uni(1, obj_col)), 3)) cut.emplace_back(t.first, -t.second);
        i128 a2 = 0;
        for (auto& [i, a] : cut) a2 += i128{a} * X[i];
        p.add_row('L', cut, static_cast<i64>(lprelax::ceil_div(a2, Q)) + uni(0, 1));
      }
    }
  }
  const int extra = static_cast<int>(uni(1, 4));
  for (int r = 0; r < extra; ++r) {
    const int s = static_cast<int>(uni(0, 4));
    const char sense = s <= 2 ? 'L' : s == 3 ? 'G' : 'E';
    std::vector<std::pair<int, i64>> row;
    for (int j = 0; j < p.n(); ++j)
      if (uni(0, 1)) row.emplace_back(j, coef_for(j, sense, 3));
    i128 act = 0;
    for (auto& [i, a] : row) act += i128{a} * X[i];
    const i64 slack = uni(0, 2) == 0 ? 0 : uni(0, 2);
    i64 b = sense == 'E' ? static_cast<i64>(act / Q)
            : sense == 'L' ? static_cast<i64>(lprelax::ceil_div(act, Q)) + slack
                           : static_cast<i64>(lprelax::floor_div(act, Q)) - slack;
    p.add_row(sense, row, b);
  }
  for (int j = 0; j < p.n(); ++j) {
    if (p.kinds[j] != 'I') continue;
    if (j == obj_col ? uni(0, 3) == 0 : uni(0, 3) != 0) p.links.push_back(j);
  }
  std::shuffle(p.links.begin(), p.links.end(), rng);
  return g;
}

void suite_planted(Count& cnt, int trials) {
  for (int t = 0; t < trials; ++t) {
    const Planted g = gen_planted();
    const Inst& p = g.p;
    const i64 Q = g.Q;
    if (!p.feasible_q(g.X, Q)) {
      ++cnt.other_errors;
      std::printf("GENERATOR planted point infeasible, trial %d\n", t);
      continue;
    }
    const std::string opt = kOptionSets[t % 8];
    auto data = p.build(opt, uni(0, 3) == 0);
    lprelax::Solver solver(data);
    lprelax::Solver reference(p.build(opt + ",fresh"));
    ++cnt.instances;
    cnt.substituted += data->substitutions > 0;
    cnt.fbbt += data->fbbt_bounds > 0;
    cnt.static_infeasible += data->static_infeasible;
    const i128 obj = (p.objective_q(g.X) + i128{p.offset} * Q) / Q;
    Checker chk{cnt, p, *data, solver, reference, false, t, opt};
    const std::vector<std::vector<i64>> pts{g.X};
    std::vector<std::vector<i64>> inputs, outputs;
    for (int box = 0; box < 8; ++box) {
      std::vector<i64> in(2 * (p.links.size() + 1));
      const int mode = static_cast<int>(uni(0, 3));  // 0: the point exactly; 3: anywhere
      for (std::size_t i = 0; i < p.links.size(); ++i) {
        const i64 v = g.X[p.links[i]] / Q;
        i64 l = v - uni(0, 2), h = v + uni(0, 2);
        if (mode == 0) l = h = v;
        if (mode == 3) { l = v + uni(-3, 2); h = l + uni(0, 3); }
        in[2 + 2 * i] = l;
        in[3 + 2 * i] = h;
      }
      if (p.sense == "sat") {
        in[0] = in[1] = 0;
      } else {
        const bool max = p.sense == "max";
        i64 zl = static_cast<i64>(obj) - uni(0, 3), zu = static_cast<i64>(obj) + uni(0, 3);
        if (uni(0, 2) == 0) { if (max) zl = static_cast<i64>(obj); else zu = static_cast<i64>(obj); }
        if (uni(0, 2) == 0) { if (max) zu = static_cast<i64>(obj) + 100; else zl = static_cast<i64>(obj) - 100; }
        if (uni(0, 5) == 0) { zl = static_cast<i64>(obj) + uni(-6, 6); zu = zl + uni(0, 6); }
        in[0] = zl;
        in[1] = zu;
      }
      inputs.push_back(in);
      outputs.push_back(chk.run(in, pts, Q));
    }
    for (int box = 7; box >= 0; --box) {
      if (call(solver, inputs[box]) != outputs[box]) {
        ++cnt.impure;
        std::printf("IMPURE (order) planted trial %d options '%s'\n", t, opt.c_str());
      }
    }
    cnt.tightened += solver.stats.bound_tightened;
    cnt.repairs += solver.stats.repairs;
  }
}

// ---------------------------------------------------------------------------
// Differential against lp_bb

void suite_lp_bb(Count& cnt, int trials) {
  const char* option_sets[] = {"rcf,warm,fresh", "rcf,cold,fresh", "bound,warm,fresh", "bound,cold,fresh",
                               "rcf,warm,reuse", "rcf,cold,reuse", "rcf,warm,fresh,scale=4",
                               "rcf,cold,fresh,presolve"};
  for (int t = 0; t < trials; ++t) {
    const int n = static_cast<int>(uni(1, 6)), m = static_cast<int>(uni(0, 4));
    const bool maximise = uni(0, 1) == 1;
    std::vector<i64> c, lo, hi, rhs;
    std::vector<char> sense;
    std::vector<std::vector<i64>> a;
    for (int j = 0; j < n; ++j) {
      c.push_back(uni(-6, 9));
      i64 l = uni(-2, 1);
      lo.push_back(l);
      hi.push_back(l + uni(0, 3));
    }
    for (int i = 0; i < m; ++i) {
      std::vector<i64> row(n);
      i64 act = 0;
      for (int j = 0; j < n; ++j) {
        row[j] = uni(0, 2) == 0 ? 0 : uni(-5, 7);
        act += row[j] * uni(lo[j], hi[j]);
      }
      a.push_back(row);
      int s = static_cast<int>(uni(0, 4));
      sense.push_back(s <= 2 ? 'L' : (s == 3 ? 'G' : 'E'));
      rhs.push_back(act + (sense.back() == 'E' ? 0 : uni(-4, 4)));
    }
    const std::string opt = option_sets[t % 8];
    // lp_bb's arguments.
    std::vector<i64> starts{0}, cols, coef;
    for (int i = 0; i < m; ++i) {
      for (int j = 0; j < n; ++j)
        if (a[i][j] != 0) { cols.push_back(j + 1); coef.push_back(a[i][j]); }
      starts.push_back(static_cast<i64>(cols.size()));
    }
    std::vector<std::string> sb{std::to_string(n), maximise ? "max" : "min", join(c),
                                std::string(sense.begin(), sense.end()), join(rhs), join(starts),
                                join(cols), join(coef), join(lo), join(hi), opt};
    std::vector<const char*> ab;
    for (auto& x : sb) ab.push_back(x.c_str());
    auto bb_data = lpbb::parse_data(ab.data(), ab.size());
    // The same instance as lp_relax/1.
    Inst p;
    p.sense = maximise ? "max" : "min";
    for (int j = 0; j < n; ++j) { p.add_col('I', lo[j], hi[j], lo[j], hi[j]); p.c[j] = c[j]; p.links.push_back(j); }
    for (int i = 0; i < m; ++i) {
      std::vector<std::pair<int, i64>> row;
      for (int j = 0; j < n; ++j)
        if (a[i][j] != 0) row.emplace_back(j, a[i][j]);
      p.add_row(sense[i], row, rhs[i]);
    }
    auto data = p.build(opt);
    if (data->substitutions > 0) { ++cnt.substituted; continue; }  // not expressible in lp_bb's terms
    ++cnt.instances;
    lpbb::Solver bb(bb_data);
    lprelax::Solver lr(data);
    i64 cmin = 0, cmax = 0;
    for (int j = 0; j < n; ++j) {
      cmin += std::min(c[j] * lo[j], c[j] * hi[j]);
      cmax += std::max(c[j] * lo[j], c[j] * hi[j]);
    }
    for (int box = 0; box < 8; ++box) {
      std::vector<i64> in(2 * (n + 1));
      std::vector<i64> lb(n), ub(n);
      for (int j = 0; j < n; ++j) {
        lb[j] = uni(lo[j], hi[j]);
        ub[j] = uni(lb[j], hi[j]);
        if (uni(0, 2) == 0) { lb[j] = lo[j]; ub[j] = hi[j]; }
        in[2 + 2 * j] = lb[j];
        in[3 + 2 * j] = ub[j];
      }
      i64 zl = uni(cmin - 2, cmax + 2), zu = uni(cmin - 2, cmax + 2);
      if (zl > zu) std::swap(zl, zu);
      if (uni(0, 2) == 0) zl = cmin - 1;
      if (uni(0, 2) == 0) zu = cmax + 1;
      in[0] = zl;
      in[1] = zu;
      std::vector<i64> out_bb(in.size());
      lpbb::propagate(bb, blackbox::Input(in.data(), in.size()), blackbox::Output(out_bb.data(), out_bb.size()));
      bool ok = false;
      const lprelax::Stats before = lr.stats;
      const std::vector<i64> out = call(lr, in, &ok);
      ++cnt.calls;
      if (lr.stats.unsafe_skips > before.unsafe_skips) ++cnt.skips;
      cnt.add_skips(before, lr.stats);
      if (failed(out)) ++cnt.failures;
      for (std::size_t k = 2; k < out.size(); ++k) cnt.fixings += out[k] != in[k];
      if (out != out_bb) {
        ++cnt.mismatch;
        if (cnt.mismatch <= 10) std::printf("MISMATCH with lp_bb trial %d box %d options %s\n", t, box, opt.c_str());
      }
      // Soundness against lp_bb's own brute-force criterion is lp_bb's test;
      // here, strength against the LP optimum.
      if (ok && !failed(out) && scale_of(opt) >= 20) {
        HighsModelStatus st;
        const double opt_val = lp_optimum(*data, lb, ub, st);
        if (st == HighsModelStatus::kOptimal) {
          const i64 cap = data->maximise ? out[1] : -out[0];
          const i64 zhi = data->maximise ? zu : -zl;
          const i64 expect = std::min<i64>(zhi, static_cast<i64>(std::floor(opt_val + 1e-6)));
          if (cap > expect) ++cnt.weak;
        }
      }
    }
    cnt.tightened += lr.stats.bound_tightened;
  }
}

// ---------------------------------------------------------------------------
// Hand-written substitution cases, against brute force on every sub-box.

void check_all_boxes(Count& cnt, const Inst& p, const std::string& opt, const char* label) {
  auto data = p.build(opt);
  lprelax::Solver solver(data);
  lprelax::Solver reference(p.build(opt + ",fresh"));
  ++cnt.instances;
  cnt.substituted += data->substitutions > 0;
  const auto pts = enumerate(p);
  Checker chk{cnt, p, *data, solver, reference, true, static_cast<int>(cnt.instances), std::string(label) + " " + opt};
  const std::size_t L = p.links.size();
  // Every sub-box of the linked ranges, with a sweep of incumbents.
  std::vector<i64> in(2 * (L + 1));
  std::function<void(std::size_t)> rec = [&](std::size_t i) {
    if (i == L) {
      for (i64 zl = -12; zl <= 24; zl += 4)
        for (i64 zu : {zl + 2, i64{60}}) {
          in[0] = p.sense == "sat" ? 0 : zl;
          in[1] = p.sense == "sat" ? 0 : zu;
          chk.run(in, pts, 1);
        }
      return;
    }
    // Every value of a short range; four grid values of a long one.
    const int j = p.links[i];
    std::vector<i64> vals;
    const i64 r = p.ehi[j] - p.elo[j];
    if (r <= 4) for (i64 v = p.elo[j]; v <= p.ehi[j]; ++v) vals.push_back(v);
    else vals = {p.elo[j], p.elo[j] + r / 3, p.elo[j] + 2 * r / 3, p.ehi[j]};
    for (std::size_t a = 0; a < vals.size(); ++a)
      for (std::size_t b = a; b < vals.size(); ++b) {
        in[2 + 2 * i] = vals[a];
        in[3 + 2 * i] = vals[b];
        rec(i + 1);
      }
  };
  rec(0);
  cnt.fixings += solver.stats.fixings;
  cnt.tightened += solver.stats.bound_tightened;
}

void expect(Count& cnt, bool cond, const char* what) {
  if (!cond) {
    ++cnt.other_errors;
    std::printf("HAND check failed: %s\n", what);
  }
}

void suite_hand(Count& cnt) {
  for (const char* sense : {"max", "min"})
    for (int linked_obj = 0; linked_obj <= 1; ++linked_obj)
      for (const char* opt : {"", "bound,cold,fresh"}) {
        // Knapsack on three binaries; o is the objective column, defined by
        // o - 5 x1 - 4 x2 - 3 x3 = -2, also in the cut 2 o - 8 x1 - 6 x2 - 5 x3 <= 6.
        Inst p;
        p.sense = sense;
        for (int j = 0; j < 3; ++j) p.add_col('I', 0, 1, 0, 1);
        const int o = p.add_col('I', kNegInf, kPosInf, -2, 10);
        p.def[o] = p.add_row('E', {{o, 1}, {0, -5}, {1, -4}, {2, -3}}, -2);
        p.add_row('L', {{0, 2}, {1, 3}, {2, 1}}, 4);
        p.add_row('L', {{o, 2}, {0, -8}, {1, -6}, {2, -5}}, 6);
        p.c[o] = std::string(sense) == "max" ? 1 : -1;
        p.offset = 3;
        p.links = {0, 1, 2};
        if (linked_obj) p.links.push_back(o);
        auto d = p.build(opt);
        expect(cnt, d->substitutions == 1 && d->n == 3 && d->m == 2, "knapsack: one substitution, 3 columns, 2 rows");
        expect(cnt, d->link_col.size() == p.links.size() && (!linked_obj || d->link_col[3] == -1),
               "knapsack: the linked objective column has no LP column");
        check_all_boxes(cnt, p, opt, "knapsack");
      }
  {
    // A chain: o = 2 - w, w = x1 + 2 x2 - 1, objective 3 o. After two
    // substitutions the objective is -3 x1 - 6 x2 + const.
    Inst p;
    p.sense = "max";
    p.add_col('I', 0, 2, 0, 2);
    p.add_col('I', -1, 1, -1, 1);
    const int w = p.add_col('I', kNegInf, kPosInf, -4, 3);
    p.def[w] = p.add_row('E', {{w, 1}, {0, -1}, {1, -2}}, -1);
    const int o = p.add_col('I', kNegInf, kPosInf, -1, 6);
    p.def[o] = p.add_row('E', {{o, -1}, {w, -1}}, -2);
    p.add_row('L', {{0, 1}, {1, 1}, {o, 1}}, 4);
    p.c[o] = 3;
    p.offset = -1;
    p.links = {1, 0};
    auto d = p.build("");
    expect(cnt, d->substitutions == 2 && d->n == 2 && d->m == 1, "chain: two substitutions");
    check_all_boxes(cnt, p, "", "chain");
    check_all_boxes(cnt, p, "bound,cold,fresh", "chain");
  }
  {
    // Everything substituted: x1 = 5, objective x1 + 2.
    Inst p;
    p.sense = "max";
    p.add_col('I', kNegInf, kPosInf, 5, 5);
    p.def[0] = p.add_row('E', {{0, 1}}, 5);
    p.c[0] = 1;
    p.offset = 2;
    p.links = {0};
    auto d = p.build("");
    expect(cnt, d->n == 0 && d->m == 0 && d->link_col[0] == -1, "constant: no columns left");
    lprelax::Solver s(d);
    auto out = call(s, {0, 100, 0, 10});
    expect(cnt, out[0] == 0 && out[1] == 7 && out[2] == 0 && out[3] == 10, "constant: cap 7");
    out = call(s, {8, 100, 0, 10});
    expect(cnt, failed(out), "constant: incumbent 8 fails");
    check_all_boxes(cnt, p, "", "constant");
  }
  for (const char* opt : {"", "rcf,cold,fresh"}) {
    // The rational retry for a dual bound: max w subject to w + 2u <= x and
    // w <= u, with w, u free and continuous, x in [0, 4] linked. FBBT cannot
    // bound w or u (two infinite sides per row). The duals are 1/3 and 2/3,
    // so 2^20-rounded duals leave a nonzero reduced cost on the free u; the
    // retry with denominator 3 gives the exact bound w <= ub(x) / 3 and the
    // fixing lb(x) >= 3 lb(z).
    Inst p;
    p.sense = "max";
    const int x = p.add_col('I', 0, 4, 0, 4);
    const int w = p.add_col('C', kNegInf, kPosInf, 0, 0);
    const int u = p.add_col('C', kNegInf, kPosInf, 0, 0);
    p.add_row('L', {{w, 1}, {u, 2}, {x, -1}}, 0);
    p.add_row('L', {{w, 1}, {u, -1}}, 0);
    p.c[w] = 1;
    p.links = {x};
    auto d = p.build(opt);
    expect(cnt, d->fbbt_bounds == 0 && d->unbounded_columns == 2, "dual retry: FBBT leaves w and u free");
    lprelax::Solver s(d);
    long long checked = 0;
    for (i64 l = 0; l <= 4; ++l)
      for (i64 h = l; h <= 4; ++h)
        for (i64 zl = -2; zl <= 2; ++zl) {
          bool ok = false;
          const auto out = call(s, {zl, 100, l, h}, &ok);
          ++cnt.calls;
          const i64 cap = h / 3;
          if (!ok) { ++cnt.skips; continue; }
          ++checked;
          if (cap < zl) {
            expect(cnt, failed(out), "dual retry: cap below the incumbent fails");
          } else {
            expect(cnt, !failed(out) && out[1] == cap, "dual retry: cap = floor(ub(x) / 3)");
            expect(cnt, out[2] == std::max(l, 3 * zl) && out[3] == h, "dual retry: lb(x) >= 3 lb(z)");
          }
        }
    expect(cnt, s.stats.repairs > 0 && checked > 0, "dual retry: the rational retry ran");
    cnt.repairs += s.stats.repairs;
  }
  for (const char* opt : {"", "rcf,cold,fresh"}) {
    // The rational retry for a Farkas ray: w <= u, w + 5u <= 0, x <= w + v,
    // v <= w, with w, u, v free, x in [0, 3] linked, sat. Feasible exactly
    // when x <= 0. The only ray is (5, 1, 3, 3), which normalises to
    // (1, 1/5, 3/5, 3/5): its 2^20 rounding leaves a nonzero coefficient on
    // the free u.
    Inst p;
    p.sense = "sat";
    const int x = p.add_col('I', 0, 3, 0, 3);
    const int w = p.add_col('C', kNegInf, kPosInf, 0, 0);
    const int u = p.add_col('C', kNegInf, kPosInf, 0, 0);
    const int v = p.add_col('C', kNegInf, kPosInf, 0, 0);
    p.add_row('L', {{w, 1}, {u, -1}}, 0);
    p.add_row('L', {{w, 1}, {u, 5}}, 0);
    p.add_row('L', {{w, -1}, {v, -1}, {x, 1}}, 0);
    p.add_row('L', {{v, 1}, {w, -1}}, 0);
    p.links = {x};
    auto d = p.build(opt);
    expect(cnt, d->fbbt_bounds == 0, "farkas retry: FBBT leaves the columns free");
    lprelax::Solver s(d);
    for (i64 l = 0; l <= 3; ++l)
      for (i64 h = l; h <= 3; ++h) {
        bool ok = false;
        const auto out = call(s, {0, 0, l, h}, &ok);
        ++cnt.calls;
        if (l == 0) expect(cnt, !failed(out), "farkas retry: a feasible box survives");
        else if (ok) expect(cnt, failed(out), "farkas retry: an infeasible box fails");
        else ++cnt.skips;
      }
    expect(cnt, s.stats.repairs > 0 && s.stats.farkas_failures > 0, "farkas retry: the rational retry ran");
    cnt.repairs += s.stats.repairs;
  }
  for (int tight = 0; tight <= 1; ++tight) {
    // Substitution keeps a bound of the objective column that the other
    // columns do not imply: o = x1 + x2 with o in [-inf, 3] and x in [0, 2]
    // adds x1 + x2 <= 3; with o in [-1, 9] it adds nothing.
    Inst p;
    p.sense = "max";
    p.add_col('I', 0, 2, 0, 2);
    p.add_col('I', 0, 2, 0, 2);
    const int o = p.add_col('I', tight ? kNegInf : -1, tight ? 3 : 9, 0, 4);
    p.def[o] = p.add_row('E', {{o, 1}, {0, -1}, {1, -1}}, 0);
    p.c[o] = 1;
    p.links = {0, 1};
    auto d = p.build("");
    expect(cnt, d->substitutions == 1 && d->m == (tight ? 1 : 0), "bound rows: only a bound not implied");
    check_all_boxes(cnt, p, "", tight ? "bound rows (kept)" : "bound rows (implied)");
  }
  {
    // Substitution skipped on overflow: o = 2^20 x1 + x2 with objective
    // 2^40 o would need the coefficient 2^60 > 2^53.
    Inst p;
    p.sense = "max";
    p.add_col('I', 0, 1, 0, 1);
    p.add_col('I', 0, 1, 0, 1);
    const int o = p.add_col('I', kNegInf, kPosInf, 0, (i64{1} << 20) + 1);
    p.def[o] = p.add_row('E', {{o, 1}, {0, -(i64{1} << 20)}, {1, -1}}, 0);
    p.c[o] = i64{1} << 40;
    p.links = {0, 1};
    auto d = p.build("");
    expect(cnt, d->substitutions == 0 && d->n == 3 && d->m == 1, "overflow: the substitution is skipped");
    lprelax::Solver s(d);
    auto out = call(s, {0, i64{1} << 62, 0, 1, 0, 1});
    expect(cnt, !failed(out) && out[1] == (i64{1} << 60) + (i64{1} << 40), "overflow: cap 2^60 + 2^40");
  }
  {
    // FBBT: w unbounded, w <= x1 + x2 and w >= 2 x1 - 1 with x in [0,2]
    // gives w in [-1, 4]; a continuous v = w / 2 + 1/4 gets [-1, 3] outward
    // from [-1/4, 9/4].
    Inst p;
    p.sense = "sat";
    p.add_col('I', 0, 2, 0, 2);
    p.add_col('I', 0, 2, 0, 2);
    const int w = p.add_col('I', kNegInf, kPosInf, -1, 4);
    p.add_row('L', {{w, 1}, {0, -1}, {1, -1}}, 0);
    p.add_row('G', {{w, 1}, {0, -2}}, -1);
    const int v = p.add_col('C', kNegInf, kPosInf, 0, 0);
    p.add_row('E', {{v, 4}, {w, -2}}, 1);
    p.links = {0, 1};
    auto d = p.build("");
    expect(cnt, d->lo[w] == -1 && d->hi[w] == 4, "fbbt: integer column inward");
#ifndef LPRELAX_MUTANT_FBBT_INWARD
    expect(cnt, d->lo[v] == -1 && d->hi[v] == 3, "fbbt: continuous column outward");
#endif
    expect(cnt, d->fbbt_bounds == 4 && d->unbounded_columns == 0, "fbbt: four sides recovered");
  }
}

// ---------------------------------------------------------------------------
// Malformed arguments and the C entry points.

void suite_parse(Count& cnt) {
  Inst p;
  p.sense = "max";
  p.add_col('I', 0, 3, 0, 3);
  p.add_col('C', kNegInf, 5, 0, 0);
  p.c[0] = 2;
  p.c[1] = 1;
  p.add_row('L', {{0, 1}, {1, 1}}, 4);
  p.links = {0};
  const auto good = p.args("");
  auto try_args = [&](std::vector<std::string> a) {
    std::vector<const char*> v;
    for (auto& x : a) v.push_back(x.c_str());
    return fzn_init(v.data(), v.size());
  };
  void* inst = try_args(good);
  expect(cnt, inst != nullptr, "parse: a valid instance loads");
  struct Bad { int arg; std::string value; };
  const Bad bad[] = {{0, "lp_relax/2"},   {1, "rcf,turbo"},    {1, "scale=99"},  {2, "maximise"},
                     {3, "0"},            {3, "2x"},           {4, "0"},         {4, "inf,0"},
                     {5, "3,-inf"},       {5, "3,5,7"},        {6, "IX"},        {6, "I"},
                     {7, "3:1"},          {7, "1-2"},          {7, "1:"},        {8, "1.5"},
                     {9, "Q"},            {10, "4,5"},         {11, "0,3"},      {11, "1,2"},
                     {12, "1,3"},         {13, "1"},           {14, "2"},        {14, "1,1"},
                     {14, "3"},           {13, "1,99999999999999999"}, {4, "-1,9007199254740993"}};
  for (const auto& b : bad) {
    auto a = good;
    a[b.arg] = b.value;
    void* x = try_args(a);
    if (x != nullptr) {
      ++cnt.other_errors;
      std::printf("PARSE accepted malformed argument %d = '%s'\n", b.arg, b.value.c_str());
      fzn_free(x);
    }
  }
  {
    auto a = good;
    a[2] = "sat";  // sat with an objective
    void* x = try_args(a);
    expect(cnt, x == nullptr, "parse: sat with an objective is rejected");
    if (x) fzn_free(x);
  }
  {
    std::vector<const char*> v(14, "");
    expect(cnt, fzn_init(v.data(), v.size()) == nullptr, "parse: 14 arguments rejected");
  }
  // Null instance and wrong sizes copy the bounds.
  std::vector<i64> in{0, 10, 0, 3}, out(4, -7);
  fzn_blackbox(nullptr, in.data(), in.size(), nullptr, 0, out.data(), out.size(), nullptr, 0);
  expect(cnt, out == in, "entry: null instance copies the bounds");
  std::vector<i64> in6{0, 10, 0, 3, 0, 1}, out6(6, -7);
  fzn_blackbox(inst, in6.data(), in6.size(), nullptr, 0, out6.data(), out6.size(), nullptr, 0);
  expect(cnt, out6 == in6, "entry: wrong sizes copy the bounds");
  // A real call: max 2 x0 + x1, x0 + x1 <= 4, x1 <= 5, x1 >= ... unbounded below
  // but the objective pushes x1 up: the bound is 2 * 3 + 1 = 7 (x0 = 3, x1 = 1).
  fzn_blackbox(inst, in.data(), in.size(), nullptr, 0, out.data(), out.size(), nullptr, 0);
  expect(cnt, out[0] == 0 && out[1] == 7, "entry: cap 7 through fzn_blackbox");
  void* clone = fzn_clone(inst);
  std::vector<i64> out2(4);
  fzn_blackbox(clone, in.data(), in.size(), nullptr, 0, out2.data(), out2.size(), nullptr, 0);
  expect(cnt, out2 == out, "entry: a clone gives the same output");
  fzn_free(clone);
  fzn_free(inst);
  expect(cnt, fzn_clone(nullptr) == nullptr, "entry: clone of null");
  fzn_free(nullptr);
}

void print_count(const Count& c) {
  std::printf("suite=%s instances=%lld calls=%lld unsound=%lld impure=%lld mismatches=%lld weak_bounds=%lld "
              "skips=%lld (farkas=%lld infinite=%lld other=%lld) failures=%lld fixings=%lld tightened=%lld substituted=%lld fbbt=%lld repairs=%lld "
              "static_infeasible=%lld points_checked=%lld other_errors=%lld\n",
              c.name, c.instances, c.calls, c.unsound, c.impure, c.mismatch, c.weak, c.skips, c.skips_farkas,
              c.skips_infinite, c.skips_other, c.failures, c.fixings,
              c.tightened, c.substituted, c.fbbt, c.repairs, c.static_infeasible, c.checked, c.other_errors);
}

}  // namespace

int main(int argc, char** argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  const int scale = argc > 1 ? std::max(1, std::atoi(argv[1])) : 1;
  Count brute{"brute"}, planted{"planted"}, diff{"lp_bb"}, hand{"hand"}, parse{"parse"}, adapt{"adapt"};
  suite_parse(parse);
  suite_hand(hand);
  suite_brute(brute, 3000 * scale);
  suite_planted(planted, 3000 * scale);
  suite_lp_bb(diff, 2000 * scale);
  suite_adapt(adapt, 300 * scale);
  long long calls = 0, unsound = 0, errors = 0, weak = 0, skips = 0;
  for (const Count* c : {&parse, &hand, &brute, &planted, &diff, &adapt}) {
    print_count(*c);
    calls += c->calls;
    unsound += c->unsound;
    skips += c->skips;
    errors += c->unsound + c->impure + c->mismatch + c->other_errors;
  }
  // Strength is required where the LP is lp_bb's (direct objective, finite
  // bounds); in the other suites weak bounds are reported only.
  weak = diff.weak;
  std::printf("lp_relax test: calls=%lld unsound=%lld errors=%lld weak_bounds=%lld skips=%lld "
              "(weak bounds outside the lp_bb suite: %lld)\n",
              calls, unsound, errors, weak, skips, brute.weak + hand.weak);
  return errors == 0 && weak == 0 ? 0 : 1;
}
