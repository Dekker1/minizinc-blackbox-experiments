// Time-dependent transition propagator for MiniZinc's blackbox_dll interface.
//
// One constraint instance per allowed arc (i, j). Variables, in order:
//   1. before   0/1, node i directly precedes node j
//   2. leave_i  end of service (or departure) at node i
//   3. reach_j  start of service (or return) at node j
// Relation: before = 1  ->  reach_j >= arr(leave_i), with arr(t) = t + tr(t)
// nondecreasing (FIFO).
//
// fzn_init receives the pair's seven integer coefficients
//   base, amp1, period1, shift1, amp2, period2, shift2
// and evaluates
//   tr(t) = ceil(base + amp1 * (1 + sin(2 pi (t + shift1) / period1)) / 2
//                     + amp2 * (1 + sin(2 pi (t + shift2) / period2)) / 2)
// in the same operation order as tdlib.py, which writes the tables of the table baseline.
// Build with -ffp-contract=off so that no fused multiply-add changes a result.
//
// Propagation (bounds consistent for the single relation):
//   * ub(before) = 0 or nothing to do: return the bounds unchanged.
//   * lb(before) = 1: lb(reach_j) = max(lb(reach_j), arr(lb leave_i)) and
//     ub(leave_i) = max { t <= ub(leave_i) : arr(t) <= ub(reach_j) }.
//     If arr(lb leave_i) > ub(reach_j), the raised lower bound empties reach_j.
//   * before unfixed: ub(before) = 0 if arr(lb leave_i) > ub(reach_j).
// Reason blueprint (models/reason-exact.mzn): lb(reach_j) <- lb(before),
// lb(leave_i); ub(leave_i) <- lb(before), ub(reach_j); ub(before) <- lb(leave_i),
// ub(reach_j). Each output names the two input bounds it is a function of.

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>

#include "../../common/blackbox/bounds.hpp"

namespace {

constexpr double kPi = 3.14159265358979323846;  // == Python's math.pi

// Parsed coefficients of one ordered pair. Immutable after fzn_init and
// shared by every clone of the instance.
struct Pair {
  std::int64_t base = 0, amp1 = 0, period1 = 1, shift1 = 0, amp2 = 0, period2 = 1, shift2 = 0;

  std::int64_t transition(std::int64_t t) const {
    const double x1 = 2.0 * kPi * static_cast<double>(t + shift1) / static_cast<double>(period1);
    const double x2 = 2.0 * kPi * static_cast<double>(t + shift2) / static_cast<double>(period2);
    const double f = static_cast<double>(base) + static_cast<double>(amp1) * (1.0 + std::sin(x1)) / 2.0 +
                     static_cast<double>(amp2) * (1.0 + std::sin(x2)) / 2.0;
    return static_cast<std::int64_t>(std::ceil(f));
  }
  std::int64_t arrival(std::int64_t t) const { return t + transition(t); }

  // Largest t in [lo, hi] with arrival(t) <= limit, given arrival(lo) <= limit.
  std::int64_t latest_end(std::int64_t lo, std::int64_t hi, std::int64_t limit) const {
    if (arrival(hi) <= limit) return hi;
    // Invariant: arrival(lo) <= limit < arrival(hi).
    while (hi - lo > 1) {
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
  std::shared_ptr<const Pair> pair;
};

std::shared_ptr<const Pair> parse(const char** args, std::size_t args_size) {
  if (args_size != 7) return nullptr;
  std::int64_t v[7];
  for (std::size_t k = 0; k < 7; ++k) {
    std::size_t used = 0;
    const std::string text(args[k]);
    v[k] = std::stoll(text, &used);
    if (used != text.size()) return nullptr;
  }
  if (v[2] <= 0 || v[5] <= 0) return nullptr;
  auto p = std::make_shared<Pair>();
  p->base = v[0];
  p->amp1 = v[1];
  p->period1 = v[2];
  p->shift1 = v[3];
  p->amp2 = v[4];
  p->period2 = v[5];
  p->shift2 = v[6];
  return p;
}

// The variables of a call, by position (see the file comment).
enum : std::size_t { kBefore, kLeave, kReach, kVariables };

// The bounds of those variables in a blackbox::Input or Output.
template <class View> auto before(const View& v) { return v[kBefore]; }
template <class View> auto leave(const View& v) { return v[kLeave]; }
template <class View> auto reach(const View& v) { return v[kReach]; }

// Tightens out, which starts as a copy of in.
// Bounds beyond +-kBig (64-bit bounds of a variable without a declared
// domain, as Huub passes them) are treated as unknown, so t + shift cannot
// overflow and the double evaluation stays exact. Capping ub(leave) is exact
// when ub(reach) <= kBig, because arr(t) >= t.
constexpr std::int64_t kBig = std::int64_t{1} << 40;

void propagate(const Pair& p, const blackbox::Input& in, const blackbox::Output& out) {
  if (before(in).ub() <= 0) return;  // i is not directly before j: no constraint
  if (leave(in).lb() > leave(in).ub() || reach(in).lb() > reach(in).ub()) return;  // already empty
  if (leave(in).lb() < -kBig || leave(in).lb() > kBig) return;
  const std::int64_t earliest_arrival = p.arrival(leave(in).lb());
  const bool fits = earliest_arrival <= reach(in).ub();
  if (before(in).lb() >= 1) {
    reach(out).set_lb(std::max(reach(in).lb(), earliest_arrival));  // > ub(reach) when !fits
    if (fits && reach(in).ub() <= kBig)
      leave(out).set_ub(p.latest_end(leave(in).lb(), std::min(leave(in).ub(), kBig), reach(in).ub()));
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
    auto pair = parse(args, args_size);
    if (!pair) return nullptr;
    return new Instance{std::move(pair)};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    return new Instance{static_cast<Instance*>(instance)->pair};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  delete static_cast<Instance*>(instance);
}

// Without valid instance data or with unexpected sizes the bounds are
// returned unchanged, which is always sound.
FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(void* instance, const std::int64_t* int_in,
                                                        std::size_t int_in_size, const double* /*float_in*/,
                                                        std::size_t /*float_in_size*/, std::int64_t* int_out,
                                                        std::size_t int_out_size, double* /*float_out*/,
                                                        std::size_t /*float_out_size*/) noexcept {
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  if (instance == nullptr || in.size() != 2 * kVariables || out.size() != 2 * kVariables) return;
  propagate(*static_cast<Instance*>(instance)->pair, in, out);
}

}  // extern "C"
