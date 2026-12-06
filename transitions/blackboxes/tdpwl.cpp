// Piecewise-linear time-dependent transition propagator for MiniZinc's
// blackbox_dll interface.
//
// One constraint instance per allowed arc (i, j). Variables, in order:
//   1. before   0/1, node i directly precedes node j
//   2. leave_i  end of service (or departure) at node i
//   3. reach_j  start of service (or return) at node j
// Relation: before = 1  ->  reach_j >= arr(leave_i), arr nondecreasing (FIFO).
//
// fzn_init receives the arc's segments: K, then K quadruples (start, P, Q, R).
// From start_k up to start_{k+1} - 1, arr(t) = ceil((P_k t + Q_k) / R_k), in
// exact integer arithmetic (tdlib.py writes the same segments; the tests check
// them against the direct evaluation). Times below start_1 use segment 1.
//
// Propagation (bounds consistent for the single relation), as in tdsine.cpp:
//   * ub(before) = 0, or an empty input interval: bounds unchanged.
//   * lb(before) = 1: lb(reach_j) = max(lb(reach_j), arr(lb leave_i)) and
//     ub(leave_i) = max { t <= ub(leave_i) : arr(t) <= ub(reach_j) }.
//     If arr(lb leave_i) > ub(reach_j), the raised lower bound empties reach_j.
//   * before unfixed: ub(before) = 0 if arr(lb leave_i) > ub(reach_j).
// Reason blueprint (models/reason-exact.mzn): lb(reach_j) <- lb(before),
// lb(leave_i); ub(leave_i) <- lb(before), ub(reach_j); ub(before) <-
// lb(leave_i), ub(reach_j).

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace {

std::int64_t ceil_div(std::int64_t a, std::int64_t b) {  // b > 0
  const std::int64_t q = a / b;
  return (a % b != 0 && a > 0) ? q + 1 : q;
}

// Immutable after fzn_init and shared by every clone of the instance.
struct Arc {
  std::vector<std::int64_t> start, p, q, r;

  std::int64_t arrival(std::int64_t t) const {
    // Last segment whose start is <= t (segment 0 for earlier times).
    const auto it = std::upper_bound(start.begin(), start.end(), t);
    const std::size_t k = it == start.begin() ? 0 : static_cast<std::size_t>(it - start.begin()) - 1;
    return ceil_div(p[k] * t + q[k], r[k]);
  }

  // Largest t in [lo, hi] with arrival(t) <= limit, given arrival(lo) <= limit.
  std::int64_t latest_leave(std::int64_t lo, std::int64_t hi, std::int64_t limit) const {
    if (arrival(hi) <= limit) return hi;
    while (hi - lo > 1) {  // invariant: arrival(lo) <= limit < arrival(hi)
      const std::int64_t mid = lo + (hi - lo) / 2;
      if (arrival(mid) <= limit) {
        lo = mid;
      } else {
        hi = mid;
      }
    }
    return lo;
  }
};

struct Instance {
  std::shared_ptr<const Arc> arc;
};

bool parse_int(const char* s, std::int64_t& v) {
  const std::string text(s);
  std::size_t used = 0;
  v = std::stoll(text, &used);
  return used == text.size();
}

std::shared_ptr<const Arc> parse(const char** args, std::size_t args_size) {
  if (args_size < 1) return nullptr;
  std::int64_t k = 0;
  if (!parse_int(args[0], k) || k < 1 || args_size != 1 + 4 * static_cast<std::size_t>(k)) return nullptr;
  auto a = std::make_shared<Arc>();
  for (std::int64_t s = 0; s < k; ++s) {
    std::int64_t v[4];
    for (int f = 0; f < 4; ++f) {
      if (!parse_int(args[1 + 4 * s + f], v[f])) return nullptr;
    }
    if (v[3] <= 0 || v[1] < 0) return nullptr;
    if (!a->start.empty() && v[0] <= a->start.back()) return nullptr;
    a->start.push_back(v[0]);
    a->p.push_back(v[1]);
    a->q.push_back(v[2]);
    a->r.push_back(v[3]);
  }
  return a;
}

// The variables of a call, by position (see the file comment).
enum : std::size_t { kBefore, kLeave, kReach, kVariables };

// The bounds of those variables in a blackbox::Input or Output.
template <class View> auto before(const View& v) { return v[kBefore]; }
template <class View> auto leave(const View& v) { return v[kLeave]; }
template <class View> auto reach(const View& v) { return v[kReach]; }

// Tightens out, which starts as a copy of in.
// Bounds beyond +-kBig (a solver passing 64-bit bounds for a variable without
// a declared domain, as Huub does) are treated as unknown: the propagation
// that would need them is skipped, so P * t + Q cannot overflow (|P| and |Q|
// are far below 2^22 for every instance written by tdlib.py). Capping
// ub(leave) at kBig is exact when ub(reach) <= kBig, because arr(t) >= t.
constexpr std::int64_t kBig = std::int64_t{1} << 40;

void propagate(const Arc& a, const blackbox::Input& in, const blackbox::Output& out) {
  if (before(in).ub() <= 0) return;
  if (leave(in).lb() > leave(in).ub() || reach(in).lb() > reach(in).ub()) return;
  if (leave(in).lb() < -kBig || leave(in).lb() > kBig) return;
  const std::int64_t earliest = a.arrival(leave(in).lb());
  const bool fits = earliest <= reach(in).ub();
  if (before(in).lb() >= 1) {
    reach(out).set_lb(std::max(reach(in).lb(), earliest));  // > ub(reach) when !fits
    if (fits && reach(in).ub() <= kBig)
      leave(out).set_ub(a.latest_leave(leave(in).lb(), std::min(leave(in).ub(), kBig), reach(in).ub()));
  } else if (!fits) {
    before(out).set_ub(0);
  }
}

}  // namespace

#if defined(_WIN32)
#define FZN_BLACKBOX_EXPORT __declspec(dllexport)
#define FZN_BLACKBOX_CALL __stdcall
#else
#define FZN_BLACKBOX_EXPORT __attribute__((visibility("default")))
#define FZN_BLACKBOX_CALL
#endif

extern "C" {

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_init(const char** args, std::size_t args_size) noexcept {
  try {
    auto arc = parse(args, args_size);
    if (!arc) return nullptr;
    return new Instance{std::move(arc)};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    return new Instance{static_cast<Instance*>(instance)->arc};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  delete static_cast<Instance*>(instance);
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(void* instance, const std::int64_t* int_in,
                                                        std::size_t int_in_size, const double* /*float_in*/,
                                                        std::size_t /*float_in_size*/, std::int64_t* int_out,
                                                        std::size_t int_out_size, double* /*float_out*/,
                                                        std::size_t /*float_out_size*/) noexcept {
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  if (instance == nullptr || in.size() != 2 * kVariables || out.size() != 2 * kVariables) return;
  propagate(*static_cast<Instance*>(instance)->arc, in, out);
}

}  // extern "C"
