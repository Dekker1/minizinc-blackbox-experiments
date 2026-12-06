// Bounds propagator for the queueing control problem of Terekhov and Beck
// (JAIR 2008; problem P1 of Berman, Wang and Sapna 2005), for MiniZinc's
// blackbox_dll interface.
//
// Build: software/install.sh queueing, which installs libqueue_bb.{dylib,so}
// and writes models/blackbox_libs.mzn with its absolute path.
//
// Variables, one [lb, ub] pair each, in this order (the views of
// ../../common/blackbox/bounds.hpp index them):
//
//   k_0 .. k_{N-1}   switching points (k_N = S is implicit)
//   wq               ceil(scale * Wq), expected waiting time
//   b                floor(scale * B), expected back-room workers
//   S, lam, mu, scale   fixed parameters: capacity, arrival rate, service
//                       rate, scale factor
//
// The relation is: k is a policy (0 <= k_0 < ... < k_{N-1} < S) and wq, b are
// the scaled values of that policy, evaluated exactly as in
// queueing/evaluate.py `stable` (Python) and models/queue-eval.mzn
// (MiniZinc), so that the table, the blackbox and the reference agree to the
// last bit.
//
// Wq and B are non-decreasing in every k_i (Berman et al., Theorem 1;
// tests/test_queueing.py checks the computed integers). So, with L the
// smallest and U the largest policy in the box (lower bounds closed upwards
// under k_{i-1} < k_i, upper bounds closed downwards):
//
//   lb(wq) = W(L)   ub(wq) = W(U)   lb(b) = B(L)   ub(b) = B(U)
//   ub(k_i) = largest v with W(gmin_i(v)) <= ub(wq) and B(gmin_i(v)) <= ub(b)
//   lb(k_i) = smallest v with W(gmax_i(v)) >= lb(wq) and B(gmax_i(v)) >= lb(b)
//
// where gmin_i(v) sets k_i = v and every other k_j to the smallest value its
// lower bound and the ordering allow, and gmax_i(v) to the largest. This is
// the paper's Bl- and Wq-based shaving (Section 5), as a propagator. Each
// new bound depends on a fixed set of input bounds, so the static reason
// blueprint (models/queue-reason.mzn) is exact:
//
//   lb(wq), lb(b) <- lb(k_j) for all j       ub(wq), ub(b) <- ub(k_j) for all j
//   ub(k_i) <- ub(wq), ub(b), lb(k_j) j != i  lb(k_i) <- lb(wq), lb(b), ub(k_j) j != i
//
// The upper bounds of other switching points are deliberately not used for
// ub(k_i) (and lower bounds not for lb(k_i)): the model's ordering
// constraints do that pruning, and using them would break the blueprint.
// When no value qualifies the bound is set one past the opposite end, which
// empties the domain; by monotonicity that is implied by the cited bounds.
//
// Every output is computed from the input bounds of this call (no internal
// fixpoint), as Chuffed builds each reason when the bound is set.

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace {

using i64 = std::int64_t;

constexpr double kNearOne = 0.25;  // evaluate.NEAR_ONE
constexpr std::size_t kParams = 4;  // S, lam, mu, scale

struct Params {
  i64 S, lam, mu, scale;
  int N;

  // The variables of a call, by position (see the file comment).
  std::size_t switch_point_var(int i) const { return static_cast<std::size_t>(i); }
  std::size_t wq_var() const { return static_cast<std::size_t>(N); }
  std::size_t b_var() const { return wq_var() + 1; }
  std::size_t capacity_var() const { return b_var() + 1; }
  std::size_t arrival_rate_var() const { return b_var() + 2; }
  std::size_t service_rate_var() const { return b_var() + 3; }
  std::size_t scale_factor_var() const { return b_var() + 4; }

  // The bounds of those variables in an Input or an Output.
  template <class View> auto switch_point(const View& v, int i) const { return v[switch_point_var(i)]; }
  template <class View> auto wq(const View& v) const { return v[wq_var()]; }
  template <class View> auto b(const View& v) const { return v[b_var()]; }
  template <class View> auto capacity(const View& v) const { return v[capacity_var()]; }
  template <class View> auto arrival_rate(const View& v) const { return v[arrival_rate_var()]; }
  template <class View> auto service_rate(const View& v) const { return v[service_rate_var()]; }
  template <class View> auto scale_factor(const View& v) const { return v[scale_factor_var()]; }
};

struct Eval {
  i64 wq;
  i64 b;
};

// Mirrors evaluate.stable, operation by operation.
class Evaluator {
 public:
  explicit Evaluator(const Params& p) : p_(p), loga_(p.N + 1), e_(p.N + 1), r_(p.N), logr_(p.N) {
    for (int i = 0; i < p.N; ++i) {
      r_[i] = static_cast<double>(p.lam) / static_cast<double>((i + 1) * p.mu);
      logr_[i] = std::log(r_[i]);
    }
  }

  // k has N entries; k_N = S.
  Eval operator()(const std::vector<i64>& k) {
    const int N = p_.N;
    auto kk = [&](int i) { return i < N ? k[i] : p_.S; };
    loga_[0] = 0.0;
    for (int i = 0; i < N; ++i) loga_[i + 1] = loga_[i] + static_cast<double>(kk(i + 1) - kk(i)) * logr_[i];
    double m = loga_[0];
    for (int i = 1; i <= N; ++i) m = std::max(m, loga_[i]);
    for (int i = 0; i <= N; ++i) e_[i] = std::exp(loga_[i] - m);
    double Z = 0.0, Lq = 0.0;
    for (int i = 0; i < N; ++i) {
      const double r = r_[i];
      const i64 d = kk(i + 1) - kk(i);
      const i64 c = kk(i) - i;
      double rest, hq;
      if (d == 1) {
        rest = 0.0;
        hq = 0.0;
      } else if (std::fabs(r - 1.0) < kNearOne) {
        rest = 0.0;
        hq = 0.0;
        double t = e_[i];
        for (i64 mm = 1; mm < d; ++mm) {
          t *= r;
          rest += t;
          hq += static_cast<double>(mm - 1) * t;
        }
      } else {
        const i64 n = d - 1;
        rest = (e_[i] * r - e_[i + 1]) / (1.0 - r);
        hq = (r * r * e_[i] - static_cast<double>(n) * e_[i + 1] + static_cast<double>(n - 1) * r * e_[i + 1]) /
             ((1.0 - r) * (1.0 - r));
      }
      const double mass = e_[i] + rest;
      Z += mass;
      Lq += static_cast<double>(c) * mass + hq;
    }
    Lq += static_cast<double>(p_.S - N) * e_[N];
    const double Wq = Lq / (static_cast<double>(p_.lam) * Z);
    const double total = Z + e_[N];
    const double PS = e_[N] / total;
    const double x = static_cast<double>(p_.scale * (N * p_.mu - p_.lam));
    Eval out;
    out.wq = static_cast<i64>(std::ceil(static_cast<double>(p_.scale) * Wq));
    out.b = static_cast<i64>(std::floor((x + static_cast<double>(p_.scale * p_.lam) * PS) / static_cast<double>(p_.mu)));
    return out;
  }

 private:
  Params p_;
  std::vector<double> loga_, e_, r_, logr_;
};

// Tightens out, which starts as a copy of in.
void propagate(const Params& p, const blackbox::Input& in, const blackbox::Output& out) {
  const int N = p.N;
  std::vector<i64> lo(N), hi(N), L(N), U(N), x(N);
  for (int i = 0; i < N; ++i) {
    lo[i] = p.switch_point(in, i).lb();
    hi[i] = p.switch_point(in, i).ub();
    if (lo[i] > hi[i]) return;
  }
  const i64 wlo = p.wq(in).lb(), whi = p.wq(in).ub(), blo = p.b(in).lb(), bhi = p.b(in).ub();
  if (wlo > whi || blo > bhi) return;
  // Bounds closed under the ordering: L from the lower bounds upwards, U from
  // the upper bounds downwards. An empty closure is the ordering constraints'
  // failure to report.
  for (int i = 0; i < N; ++i) L[i] = std::max(lo[i], i == 0 ? i64{0} : L[i - 1] + 1);
  for (int i = N - 1; i >= 0; --i) U[i] = std::min(hi[i], i == N - 1 ? p.S - 1 : U[i + 1] - 1);
  for (int i = 0; i < N; ++i)
    if (L[i] > U[i]) return;

  Evaluator f(p);
  const Eval at_lo = f(L), at_hi = f(U);
  p.wq(out).set_lb(std::max(wlo, at_lo.wq));
  p.wq(out).set_ub(std::min(whi, at_hi.wq));
  p.b(out).set_lb(std::max(blo, at_lo.b));
  p.b(out).set_ub(std::min(bhi, at_hi.b));

  for (int i = 0; i < N; ++i) {
    // Upper bound of k_i from ub(wq), ub(b), lb(k_j), j != i.
    // gmin_i(v): L below i (lower bounds of j < i only), v, then the
    // smallest values above v allowed by lo_j, j > i.
    auto gmin = [&](i64 v) {
      for (int j = 0; j < i; ++j) x[j] = L[j];
      x[i] = v;
      for (int j = i + 1; j < N; ++j) x[j] = std::max(lo[j], x[j - 1] + 1);
    };
    auto fits_below = [&](i64 v) {
      gmin(v);
      const Eval e = f(x);
      return e.wq <= whi && e.b <= bhi;
    };
    {
      // Feasible values form a prefix of [a, top]; find its end.
      const i64 a = L[i];
      const i64 top = std::min(hi[i], p.S - N + i);
      i64 lo_s = a - 1, hi_s = top;  // answer in [lo_s, hi_s]; a - 1 = none
      while (lo_s < hi_s) {
        const i64 mid = hi_s - (hi_s - lo_s) / 2;
        if (fits_below(mid)) lo_s = mid; else hi_s = mid - 1;
      }
      p.switch_point(out, i).tighten_ub(lo_s);
    }
    // Lower bound of k_i from lb(wq), lb(b), ub(k_j), j != i.
    auto gmax = [&](i64 v) {
      for (int j = N - 1; j > i; --j) x[j] = U[j];
      x[i] = v;
      for (int j = i - 1; j >= 0; --j) x[j] = std::min(hi[j], x[j + 1] - 1);
    };
    auto fits_above = [&](i64 v) {
      gmax(v);
      const Eval e = f(x);
      return e.wq >= wlo && e.b >= blo;
    };
    {
      // Feasible values form a suffix of [bottom, b]; find its start.
      const i64 bottom = std::max<i64>(lo[i], i);
      const i64 b = U[i];
      i64 lo_s = bottom, hi_s = b + 1;  // answer in [lo_s, hi_s]; b + 1 = none
      while (lo_s < hi_s) {
        const i64 mid = lo_s + (hi_s - lo_s) / 2;
        if (fits_above(mid)) hi_s = mid; else lo_s = mid + 1;
      }
      p.switch_point(out, i).tighten_lb(lo_s);
    }
  }
}

struct Instance {};

}  // namespace

#if defined(_WIN32)
#define FZN_BLACKBOX_EXPORT __declspec(dllexport)
#define FZN_BLACKBOX_CALL __stdcall
#else
#define FZN_BLACKBOX_EXPORT __attribute__((visibility("default")))
#define FZN_BLACKBOX_CALL
#endif

extern "C" {

// The propagator keeps no state: all instance data arrives as fixed variables.
FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_init(const char** /*args*/, std::size_t /*args_size*/) noexcept {
  try {
    return new Instance{};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    return new Instance{};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  delete static_cast<Instance*>(instance);
}

// Without a valid instance, with mismatched sizes or with parameters out of
// range the bounds are returned unchanged, which is always sound.
FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(
    void* instance,
    const std::int64_t* int_in, std::size_t int_in_size,
    const double* /*float_in*/, std::size_t /*float_in_size*/,
    std::int64_t* int_out, std::size_t int_out_size,
    double* /*float_out*/, std::size_t /*float_out_size*/) noexcept {
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  if (instance == nullptr || in.size() != out.size() || in.size() % 2 != 0) return;
  const std::size_t vars = in.variables();
  if (vars < 3 + kParams) return;
  const std::size_t n = vars - 2 - kParams;
  Params p{0, 0, 0, 0, static_cast<int>(n)};
  for (std::size_t x = p.capacity_var(); x < vars; ++x)
    if (!in[x].assigned()) return;  // parameters must be fixed
  p.S = p.capacity(in).value();
  p.lam = p.arrival_rate(in).value();
  p.mu = p.service_rate(in).value();
  p.scale = p.scale_factor(in).value();
  if (p.S < static_cast<i64>(n) || p.S > 100000 || p.lam <= 0 || p.mu <= 0 || p.scale <= 0) return;
  try {
    propagate(p, in, out);
  } catch (...) {
    out.copy_from(in);
  }
}

}  // extern "C"
