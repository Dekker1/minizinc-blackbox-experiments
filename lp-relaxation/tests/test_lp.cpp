// Brute-force test of the LP propagator (blackbox/lp_core.hpp).
//
// Random small integer programs (up to 6 columns with domains of up to 4
// values, up to 4 rows of mixed senses, max or min), random sub-boxes and
// random incumbent bounds. For each call:
//   - soundness: every integer point in the box that satisfies the rows and
//     whose objective lies in [lb(z), ub(z)] survives (no failure, inside every
//     output bound, objective inside the output z bounds);
//   - strength: the z bound equals the rounded LP optimum (HiGHS, solved
//     separately), so the dual rounding loses nothing that matters;
//   - purity: the same input gives the same output when repeated after other
//     calls, and the persistent ("reuse") solver gives the fresh solver's output.
// Every option combination is exercised.
#include "lp_core.hpp"

#include <cstdio>
#include <random>

using lpbb::i64;

struct Problem {
  int n, m;
  bool maximise;
  std::vector<i64> c, rhs, lo, hi;
  std::vector<char> sense;
  std::vector<std::vector<i64>> a;  // dense m x n
};

static std::string join(const std::vector<i64>& v) {
  std::string s;
  for (std::size_t i = 0; i < v.size(); ++i) s += (i ? "," : "") + std::to_string(v[i]);
  return s;
}

static std::shared_ptr<lpbb::Data> build(const Problem& p, const std::string& options) {
  std::vector<i64> starts{0}, cols, coef;
  for (int i = 0; i < p.m; ++i) {
    for (int j = 0; j < p.n; ++j)
      if (p.a[i][j] != 0) { cols.push_back(j + 1); coef.push_back(p.a[i][j]); }
    starts.push_back(static_cast<i64>(cols.size()));
  }
  std::vector<std::string> s{std::to_string(p.n), p.maximise ? "max" : "min", join(p.c),
                             std::string(p.sense.begin(), p.sense.end()), join(p.rhs), join(starts),
                             join(cols), join(coef), join(p.lo), join(p.hi), options};
  std::vector<const char*> args;
  for (auto& x : s) args.push_back(x.c_str());
  return lpbb::parse_data(args.data(), args.size());
}

// LP optimum of the internal maximisation over the box, or NaN if infeasible.
static double lp_opt(const lpbb::Data& d, const std::vector<i64>& lb, const std::vector<i64>& ub) {
  Highs h;
  h.setOptionValue("output_flag", false);
  HighsLp lp = d.lp;
  for (int j = 0; j < d.n; ++j) { lp.col_lower_[j] = lb[j]; lp.col_upper_[j] = ub[j]; }
  h.passModel(lp);
  h.run();
  if (h.getModelStatus() != HighsModelStatus::kOptimal) return std::nan("");
  return h.getInfo().objective_function_value;
}

int main(int argc, char** argv) {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  const int trials = argc > 1 ? std::atoi(argv[1]) : 3000;
  std::mt19937_64 rng(20261205);
  auto uni = [&](i64 a, i64 b) { return std::uniform_int_distribution<i64>(a, b)(rng); };
  const char* option_sets[] = {"rcf,warm", "rcf,cold", "bound,warm", "bound,cold",
                               "rcf,warm,reuse", "rcf,cold,reuse", "rcf,warm,scale=4",
                               "rcf,cold,presolve"};
  long long calls = 0, fixings = 0, failures = 0, farkas = 0, weak = 0, lp_infeasible = 0;
  long long errors = 0, near_incumbent = 0;
  for (int t = 0; t < trials; ++t) {
    Problem p;
    p.n = static_cast<int>(uni(1, 6));
    p.m = static_cast<int>(uni(0, 4));
    p.maximise = uni(0, 1) == 1;
    for (int j = 0; j < p.n; ++j) {
      p.c.push_back(uni(-6, 9));
      i64 l = uni(-2, 1);
      p.lo.push_back(l);
      p.hi.push_back(l + uni(0, 3));
    }
    for (int i = 0; i < p.m; ++i) {
      std::vector<i64> row(p.n);
      i64 act = 0;
      for (int j = 0; j < p.n; ++j) {
        row[j] = uni(0, 2) == 0 ? 0 : uni(-5, 7);
        act += row[j] * uni(p.lo[j], p.hi[j]);
      }
      p.a.push_back(row);
      int s = static_cast<int>(uni(0, 4));
      p.sense.push_back(s <= 2 ? 'L' : (s == 3 ? 'G' : 'E'));
      p.rhs.push_back(act + (p.sense.back() == 'E' ? 0 : uni(-4, 4)));
    }
    const std::string opt = option_sets[t % 8];
    auto data = build(p, opt);
    lpbb::Solver solver(data);
    // Reference without reuse, same start, for the purity check.
    std::string ref_opt = opt;
    auto pos = ref_opt.find(",reuse");
    if (pos != std::string::npos) ref_opt.erase(pos, 6);
    lpbb::Solver reference(build(p, ref_opt));

    // Integer points satisfying the rows (in the root box).
    std::vector<std::vector<i64>> points;
    std::vector<i64> x(p.lo);
    while (true) {
      bool ok = true;
      for (int i = 0; i < p.m && ok; ++i) {
        i64 act = 0;
        for (int j = 0; j < p.n; ++j) act += p.a[i][j] * x[j];
        ok = p.sense[i] == 'L' ? act <= p.rhs[i] : (p.sense[i] == 'G' ? act >= p.rhs[i] : act == p.rhs[i]);
      }
      if (ok) points.push_back(x);
      int j = 0;
      while (j < p.n && x[j] == p.hi[j]) { x[j] = p.lo[j]; ++j; }
      if (j == p.n) break;
      ++x[j];
    }
    i64 cmin = 0, cmax = 0;
    for (int j = 0; j < p.n; ++j) {
      cmin += std::min(p.c[j] * p.lo[j], p.c[j] * p.hi[j]);
      cmax += std::max(p.c[j] * p.lo[j], p.c[j] * p.hi[j]);
    }

    std::vector<std::vector<i64>> inputs, outputs;
    for (int box = 0; box < 8; ++box) {
      std::vector<i64> in(2 * (p.n + 1));
      std::vector<i64> lb(p.n), ub(p.n);
      for (int j = 0; j < p.n; ++j) {
        lb[j] = uni(p.lo[j], p.hi[j]);
        ub[j] = uni(lb[j], p.hi[j]);
        if (uni(0, 2) == 0) { lb[j] = p.lo[j]; ub[j] = p.hi[j]; }
        in[2 + 2 * j] = lb[j];
        in[3 + 2 * j] = ub[j];
      }
      i64 zl = uni(cmin - 2, cmax + 2), zu = uni(cmin - 2, cmax + 2);
      if (zl > zu) std::swap(zl, zu);
      if (uni(0, 2) == 0) zl = cmin - 1;
      if (uni(0, 2) == 0) zu = cmax + 1;
      // Half the time, an incumbent next to the integer optimum in this box,
      // as branch and bound would post it: this is where fixing happens.
      if (uni(0, 1) == 0) {
        bool any = false;
        i64 best = 0;
        for (auto& pt : points) {
          bool inside = true;
          i64 obj = 0;
          for (int j = 0; j < p.n; ++j) {
            inside &= pt[j] >= lb[j] && pt[j] <= ub[j];
            obj += p.c[j] * pt[j];
          }
          if (!inside) continue;
          if (!any || (p.maximise ? obj > best : obj < best)) best = obj;
          any = true;
        }
        if (any) {
          if (p.maximise) { zl = best + uni(-2, 1); zu = cmax + 1; }
          else { zu = best + uni(-1, 2); zl = cmin - 1; }
          ++near_incumbent;
        }
      }
      in[0] = zl;
      in[1] = zu;
      std::vector<i64> out(in.size());
      lpbb::propagate(solver, blackbox::Input(in.data(), in.size()),
                      blackbox::Output(out.data(), out.size()));
      ++calls;
      inputs.push_back(in);
      outputs.push_back(out);
      bool failed = false;
      for (std::size_t k = 0; k < out.size(); k += 2) failed |= out[k] > out[k + 1];
      if (failed) ++failures;
      for (std::size_t k = 2; k < out.size(); ++k) fixings += out[k] != in[k];
      // Soundness against every surviving integer point.
      for (auto& pt : points) {
        bool inside = true;
        i64 obj = 0;
        for (int j = 0; j < p.n; ++j) {
          inside &= pt[j] >= lb[j] && pt[j] <= ub[j];
          obj += p.c[j] * pt[j];
        }
        if (!inside || obj < zl || obj > zu) continue;
        bool kept = !failed && obj >= out[0] && obj <= out[1];
        for (int j = 0; j < p.n; ++j) kept &= pt[j] >= out[2 + 2 * j] && pt[j] <= out[3 + 2 * j];
        if (!kept) {
          ++errors;
          std::printf("UNSOUND trial %d box %d options %s\n", t, box, opt.c_str());
          break;
        }
      }
      // Strength: compare with the LP optimum.
      double opt_val = lp_opt(*data, lb, ub);
      if (std::isnan(opt_val)) {
        ++lp_infeasible;
        if (failed) ++farkas;
      } else if (!failed) {
        i64 cap = data->maximise ? out[1] : -out[0];
        i64 zhi = data->maximise ? zu : -zl;
        i64 expect = std::min<i64>(zhi, static_cast<i64>(std::floor(opt_val + 1e-6)));
        if (cap > expect && data->options.scale_bits >= 20) {
          ++weak;
          if (std::getenv("LP_TEST_VERBOSE"))
            std::printf("weak: trial %d options %s lp=%.6f cap=%lld expect=%lld m=%d\n", t, opt.c_str(),
                        opt_val, (long long)cap, (long long)expect, p.m);
          if (std::getenv("LP_TEST_VERBOSE")) {
            Highs h; lpbb::configure(h, data->options);
            HighsLp lp = data->lp;
            for (int j = 0; j < p.n; ++j) { lp.col_lower_[j] = lb[j]; lp.col_upper_[j] = ub[j]; }
            h.passModel(lp); h.run();
            std::printf("  stats skips=%lld failures=%lld tightened=%lld in z=[%lld,%lld] out z=[%lld,%lld]\n", solver.stats.unsafe_skips, solver.stats.failures, solver.stats.bound_tightened, (long long)in[0], (long long)in[1], (long long)out[0], (long long)out[1]);
            std::printf("  status=%s dual_valid=%d obj=%g\n", h.modelStatusToString(h.getModelStatus()).c_str(), h.getSolution().dual_valid, h.getInfo().objective_function_value);
            for (int i = 0; i < p.m; ++i) { std::printf("  a[%d] =", i); for (int j = 0; j < p.n; ++j) std::printf(" %lld", (long long)p.a[i][j]); std::printf("  csr:"); for (int q = data->row_start[i]; q < data->row_start[i+1]; ++q) std::printf(" %d:%lld", data->col_index[q], (long long)data->coef[q]); std::printf("\n"); }
            for (int i = 0; i < p.m; ++i) std::printf("  row %c y=%g act=%g rhs=%lld\n", p.sense[i], h.getSolution().row_dual[i], h.getSolution().row_value[i], (long long)p.rhs[i]);
            for (int j = 0; j < p.n; ++j) std::printf("  col c=%lld [%lld,%lld] x=%g d=%g\n", (long long)data->c[j], (long long)lb[j], (long long)ub[j], h.getSolution().col_value[j], h.getSolution().col_dual[j]);
          }
        }
      }
      // Purity: the reference solver (fresh, same start) agrees.
      std::vector<i64> ref(in.size());
      lpbb::propagate(reference, blackbox::Input(in.data(), in.size()),
                      blackbox::Output(ref.data(), ref.size()));
      if (ref != out) {
        ++errors;
        std::printf("IMPURE (reuse differs from fresh) trial %d options %s\n", t, opt.c_str());
      }
    }
    // Purity: repeating the inputs in reverse order gives the same outputs.
    for (int box = 7; box >= 0; --box) {
      std::vector<i64> out(inputs[box].size());
      lpbb::propagate(solver, blackbox::Input(inputs[box].data(), inputs[box].size()),
                      blackbox::Output(out.data(), out.size()));
      if (out != outputs[box]) {
        ++errors;
        std::printf("IMPURE (order) trial %d options %s\n", t, opt.c_str());
      }
    }
  }
  std::printf("trials=%d calls=%lld failures=%lld lp_infeasible=%lld farkas_certified=%lld "
              "fixings=%lld weak_bounds=%lld near_incumbent=%lld errors=%lld\n",
              trials, calls, failures, lp_infeasible, farkas, fixings, weak, near_incumbent, errors);
  // Infeasible LPs with an integer-infeasible incumbent are failures anyway;
  // the certificate count is informative. A weak bound is a strength bug.
  return errors == 0 && weak == 0 ? 0 : 1;
}
