// Unit test for blackboxes/tdpwl.cpp against brute force.
//
// For random FIFO piecewise-linear functions and random input boxes over (before, end_i,
// start_j) it checks that
//   1. the output is exactly the bounds-consistent box of the relation
//      before = 1 -> start_j >= arr(end_i), or contains an empty interval when
//      the box has no solution;
//   2. every changed bound is implied by the input bounds that the reason
//      blueprint names for it (the explanation clause is valid over a wide
//      range of values, not just inside the box);
//   3. sizes that do not match, and bad arguments, leave the bounds unchanged.
//
// Built by ../blackboxes/CMakeLists.txt; run by tests/test_transitions.py.

#include "../blackboxes/tdpwl.cpp"

#include <cstdio>
#include <limits>
#include <random>
#include <vector>

namespace {

int failures = 0;

void check(bool ok, const char* what, long trial) {
  if (!ok) {
    if (failures < 20) std::printf("FAIL trial %ld: %s\n", trial, what);
    ++failures;
  }
}

struct Box {
  std::int64_t v[6];
};

Box run(void* inst, const Box& in) {
  Box out{};
  fzn_blackbox(inst, in.v, 6, nullptr, 0, out.v, 6, nullptr, 0);
  return out;
}

// The bounds of a box, by variable.
blackbox::Input view(const Box& b) { return blackbox::Input(b.v, 6); }

}  // namespace

int main() {
  std::mt19937_64 rng(20261203);
  auto uni = [&](std::int64_t lo, std::int64_t hi) {
    return std::uniform_int_distribution<std::int64_t>(lo, hi)(rng);
  };
  const long trials = 50000;
  long changed = 0, emptied = 0;
  for (long trial = 0; trial < trials; ++trial) {
    // Random FIFO piecewise-linear arrival function: K segments, each
    // arr(t) = ceil((P t + Q) / R), Q chosen so arr does not drop at the start.
    const int K = static_cast<int>(uni(1, 5));
    std::vector<std::string> text = {std::to_string(K)};
    std::int64_t b = uni(-5, 20), prev = uni(0, 30);
    for (int k = 0; k < K; ++k) {
      const std::int64_t P = uni(0, 4), R = uni(1, 4);
      const std::int64_t Q = R * prev - P * b + uni(0, 3 * R);
      for (std::int64_t v : {b, P, Q, R}) text.push_back(std::to_string(v));
      const std::int64_t len = uni(1, 40);
      prev = ceil_div(P * (b + len - 1) + Q, R);
      b += len;
    }
    std::vector<const char*> args;
    for (const auto& s : text) args.push_back(s.c_str());
    void* inst = fzn_init(args.data(), args.size());
    check(inst != nullptr, "fzn_init failed", trial);
    void* copy = fzn_clone(inst);
    const Arc& p = *static_cast<Instance*>(inst)->arc;

    // FIFO on the test range.
    for (std::int64_t t = -5; t < 120; ++t) check(p.arrival(t + 1) >= p.arrival(t), "FIFO", trial);

    Box in{};
    const blackbox::Output box(in.v, 6);
    before(box).set_lb(uni(0, 1));
    before(box).set_ub(uni(before(box).lb(), 1));
    leave(box).set_lb(uni(0, 60));
    leave(box).set_ub(leave(box).lb() + uni(0, 30));
    reach(box).set_lb(uni(0, 80));
    reach(box).set_ub(reach(box).lb() + uni(0, 40));
    const Box out = run(copy, in);
    const blackbox::Input vin = view(in), vout = view(out);

    // 1. Brute-force bounds consistency.
    bool any = false;
    std::int64_t lo[3] = {INT64_MAX, INT64_MAX, INT64_MAX}, hi[3] = {INT64_MIN, INT64_MIN, INT64_MIN};
    for (std::int64_t b = before(vin).lb(); b <= before(vin).ub(); ++b)
      for (std::int64_t e = leave(vin).lb(); e <= leave(vin).ub(); ++e)
        for (std::int64_t s = reach(vin).lb(); s <= reach(vin).ub(); ++s) {
          if (b == 1 && s < p.arrival(e)) continue;
          any = true;
          const std::int64_t val[3] = {b, e, s};
          for (int k = 0; k < 3; ++k) {
            lo[k] = std::min(lo[k], val[k]);
            hi[k] = std::max(hi[k], val[k]);
          }
        }
    if (any) {
      for (int k = 0; k < 3; ++k) {
        check(vout[k].lb() == lo[k] && vout[k].ub() == hi[k], "not the bounds-consistent box", trial);
      }
    } else {
      bool empty = false;
      for (int k = 0; k < 3; ++k) empty = empty || vout[k].lb() > vout[k].ub();
      check(empty, "infeasible box not detected", trial);
      ++emptied;
    }

    // 2. Each change follows from the blueprint's literals alone. The clause
    // (literals -> new bound) must hold for every solution of the relation in
    // a range much wider than the box.
    std::int64_t arr_wide[141];
    for (std::int64_t e = -10; e <= 130; ++e) arr_wide[e + 10] = p.arrival(e);
    auto holds = [&](auto premise, auto conclusion) {
      for (std::int64_t b = 0; b <= 1; ++b)
        for (std::int64_t e = -10; e <= 130; ++e)
          for (std::int64_t s = -10; s <= 200; ++s) {
            if (b == 1 && s < arr_wide[e + 10]) continue;
            if (premise(b, e, s) && !conclusion(b, e, s)) return false;
          }
      return true;
    };
    if (reach(vout).lb() != reach(vin).lb()) {
      ++changed;
      check(holds([&](auto b, auto e, auto) { return b >= before(vin).lb() && e >= leave(vin).lb(); },
                  [&](auto, auto, auto s) { return s >= reach(vout).lb(); }),
            "lb(start) reason", trial);
    }
    if (leave(vout).ub() != leave(vin).ub()) {
      ++changed;
      check(holds([&](auto b, auto, auto s) { return b >= before(vin).lb() && s <= reach(vin).ub(); },
                  [&](auto, auto e, auto) { return e <= leave(vout).ub(); }),
            "ub(end) reason", trial);
    }
    if (before(vout).ub() != before(vin).ub()) {
      ++changed;
      check(holds([&](auto, auto e, auto s) { return e >= leave(vin).lb() && s <= reach(vin).ub(); },
                  [&](auto b, auto, auto) { return b <= before(vout).ub(); }),
            "ub(before) reason", trial);
    }
    check(before(vout).lb() == before(vin).lb() && leave(vout).lb() == leave(vin).lb() &&
              reach(vout).ub() == reach(vin).ub(),
          "changed a bound the blueprint says never changes", trial);

    // 3. Size mismatch leaves the bounds unchanged.
    std::int64_t small_out[4];
    fzn_blackbox(inst, in.v, 4, nullptr, 0, small_out, 4, nullptr, 0);
    check(std::equal(in.v, in.v + 4, small_out), "size mismatch changed bounds", trial);

    // 4. 64-bit bounds (Huub passes them for variables without a declared
    // domain): no overflow, and only sound changes.
    {
      constexpr std::int64_t kMin = std::numeric_limits<std::int64_t>::min();
      constexpr std::int64_t kMax = std::numeric_limits<std::int64_t>::max();
      const std::int64_t t = uni(-5, 100);
      Box wide{{1, 1, t, kMax, kMin, kMax}};
      Box w = run(inst, wide);
      check(reach(view(w)).lb() == p.arrival(t) && leave(view(w)).ub() == kMax && reach(view(w)).ub() == kMax,
            "64-bit bounds: wrong propagation", trial);
      Box open{{0, 1, kMin, kMax, kMin, kMax}};
      Box o = run(inst, open);
      check(std::equal(open.v, open.v + 6, o.v), "64-bit bounds: unbounded box changed", trial);
    }

    fzn_free(copy);
    fzn_free(inst);
  }

  // Bad arguments: no instance, bounds unchanged.
  const char* bad[5] = {"1", "0", "1", "0", "0"};  // R = 0
  void* none = fzn_init(bad, 5);
  check(none == nullptr, "R = 0 accepted", -1);
  const char* junk[5] = {"1", "0", "x", "0", "1"};
  check(fzn_init(junk, 5) == nullptr, "non-number accepted", -1);
  const char* unsorted[9] = {"2", "5", "1", "0", "1", "5", "1", "0", "1"};
  check(fzn_init(unsorted, 9) == nullptr, "unsorted segment starts accepted", -1);
  check(fzn_init(bad, 3) == nullptr, "wrong argument count accepted", -1);
  const char* negp[5] = {"1", "0", "-1", "0", "1"};
  check(fzn_init(negp, 5) == nullptr, "negative slope accepted", -1);
  Box in{{1, 1, 5, 9, 0, 2}};
  Box out = run(none, in);
  check(std::equal(in.v, in.v + 6, out.v), "null instance changed bounds", -1);

  std::printf("%ld trials, %ld bound changes checked, %ld infeasible boxes, %d failures\n", trials, changed, emptied,
              failures);
  return failures == 0 ? 0 : 1;
}
