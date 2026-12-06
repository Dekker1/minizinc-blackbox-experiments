// Soundness test for the energetic-reasoning blackbox (blackboxes/energy_bb.cpp).
//
// Random small resources (1-5 tasks, capacity <= 5, horizon near the energy
// bound, 50000 cases by default or the count given as the first argument) with random
// bounds on capacity, starts, ends, durations and heights. Every schedule
// inside the bounds is enumerated:
//   S_i + D_i = C_i, D_i * H_i = E_i, and the load never exceeds K.
// The propagator, called through the C interface, must
//   * not fail when a schedule exists, and
//   * return bounds that contain the hull of all schedules.
// It is then called again on its own output, which must stay sound. Both the
// exact mode and the weak mode (lb(D) * lb(H) energies) are checked.
//
// The test also reports how strong the propagation is: how often it detects
// infeasibility, and how many bounds it brings to the hull. Finally it times
// calls on resources of the size the models produce.

#include "../blackboxes/energy_bb.cpp"

#include <chrono>
#include <cstdlib>
#include <cstdio>
#include <random>

namespace {

struct Case {
  int n;
  std::vector<Int> energy;
  std::vector<std::int64_t> bounds;  // the [lb, ub] layout of the propagator
};

std::vector<std::int64_t> call(const Case& c, const std::vector<std::int64_t>& in, bool weak = false) {
  std::string energies;
  for (std::size_t i = 0; i < c.energy.size(); ++i) {
    if (i > 0) energies += ",";
    energies += std::to_string(c.energy[i]);
  }
  const std::string n = std::to_string(c.n);
  const char* args[] = {n.c_str(), energies.c_str(), "weak"};
  void* instance = fzn_init(args, weak ? 3 : 2);
  void* clone = fzn_clone(instance);
  std::vector<std::int64_t> out(in.size());
  fzn_blackbox(clone, in.data(), in.size(), nullptr, 0, out.data(), out.size(), nullptr, 0);
  fzn_free(clone);
  fzn_free(instance);
  return out;
}

bool failed(const std::vector<std::int64_t>& b) {
  for (std::size_t k = 0; k < b.size(); k += 2) {
    if (b[k] > b[k + 1]) return true;
  }
  return false;
}

// Hull of all schedules within the bounds, in the propagator's layout.
// Returns false if there is none. Sets too_big if enumeration would be large.
bool hull(const Case& c, const std::vector<std::int64_t>& b, std::vector<std::int64_t>& h, bool& too_big) {
  struct Choice {
    Int s, d;
  };
  std::vector<std::vector<Choice>> choices(c.n);
  const blackbox::Input in(b.data(), b.size());
  double product = 1;
  for (int i = 0; i < c.n; ++i) {
    for (Int s = Data::start(in, i).lb(); s <= Data::start(in, i).ub(); ++s) {
      for (Int d = Data::duration(in, i).lb(); d <= Data::duration(in, i).ub(); ++d) {
        if (d < 1 || c.energy[i] % d != 0) continue;
        const Int r = c.energy[i] / d;
        if (r < Data::height(in, i).lb() || r > Data::height(in, i).ub()) continue;
        if (s + d < Data::end(in, i).lb() || s + d > Data::end(in, i).ub()) continue;
        choices[i].push_back({s, d});
      }
    }
    product *= static_cast<double>(choices[i].size());
  }
  too_big = product > 2e5;
  if (too_big || product == 0) return false;
  h.assign(b.size(), 0);
  const blackbox::Output hull_bounds(h.data(), h.size());
  for (std::size_t k = 0; k < h.size(); k += 2) {
    h[k] = INT64_MAX;
    h[k + 1] = INT64_MIN;
  }
  bool any = false;
  std::vector<std::size_t> pick(c.n, 0);
  for (;;) {
    // Peak load of this combination.
    Int peak = 0;
    for (int i = 0; i < c.n; ++i) {
      const Int t = choices[i][pick[i]].s;
      Int load = 0;
      for (int j = 0; j < c.n; ++j) {
        const Choice& x = choices[j][pick[j]];
        if (x.s <= t && t < x.s + x.d) load += c.energy[j] / x.d;
      }
      peak = std::max(peak, load);
    }
    const Int k_lo = std::max<Int>(b[0], peak);
    if (k_lo <= b[1]) {
      any = true;
      h[0] = std::min(h[0], k_lo);
      h[1] = std::max(h[1], b[1]);
      for (int i = 0; i < c.n; ++i) {
        const Choice& x = choices[i][pick[i]];
        const Int vals[4] = {x.s, x.s + x.d, x.d, c.energy[i] / x.d};
        const std::size_t vars[4] = {Data::start_var(i), Data::end_var(i), Data::duration_var(i),
                                     Data::height_var(i)};
        for (int v = 0; v < 4; ++v) {
          blackbox::MutableBounds x = hull_bounds[vars[v]];
          x.set_lb(std::min(x.lb(), vals[v]));
          x.set_ub(std::max(x.ub(), vals[v]));
        }
      }
    }
    int i = 0;
    while (i < c.n && ++pick[i] == choices[i].size()) pick[i++] = 0;
    if (i == c.n) break;
  }
  return any;
}

Int pick_in(std::mt19937_64& rng, Int lo, Int hi) { return std::uniform_int_distribution<Int>(lo, hi)(rng); }

// Random sub-interval of [lo, hi], often the whole range.
void interval(std::mt19937_64& rng, Int lo, Int hi, blackbox::MutableBounds out) {
  Int a = lo, b = hi;
  if (pick_in(rng, 0, 3) == 0) a = pick_in(rng, lo, hi);
  if (pick_in(rng, 0, 3) == 0) b = pick_in(rng, a, hi);
  out.set_lb(a);
  out.set_ub(b);
}

Case random_case(std::mt19937_64& rng) {
  static const Int energies[] = {1, 2, 3, 4, 6, 6, 8, 9, 10, 12, 12};
  Case c;
  c.n = static_cast<int>(pick_in(rng, 1, 5));
  c.bounds.assign(2 * (1 + 4 * c.n), 0);
  c.bounds[0] = pick_in(rng, 0, 3);
  c.bounds[1] = pick_in(rng, std::max<Int>(2, c.bounds[0]), 5);
  Int total = 0;
  for (int i = 0; i < c.n; ++i) {
    c.energy.push_back(energies[pick_in(rng, 0, 10)]);
    total += c.energy.back();
  }
  // A horizon close to the energy bound makes the resource contended.
  const Int horizon = std::max<Int>(3, (total + c.bounds[1] - 1) / c.bounds[1] + pick_in(rng, -1, 3));
  const blackbox::Output bounds(c.bounds.data(), c.bounds.size());
  for (int i = 0; i < c.n; ++i) {
    const Int e = c.energy[i];
    // Wide bounds most of the time, narrowed sometimes.
    interval(rng, 0, horizon - 1, Data::start(bounds, i));
    Data::end(bounds, i).set_lb(Data::start(bounds, i).lb() + 1);
    Data::end(bounds, i).set_ub(horizon);
    if (pick_in(rng, 0, 3) == 0) interval(rng, Data::end(bounds, i).lb(), horizon, Data::end(bounds, i));
    interval(rng, 1, e, Data::duration(bounds, i));
    interval(rng, 1, e, Data::height(bounds, i));
  }
  return c;
}

}  // namespace

int main(int argc, char** argv) {
  const int wanted = argc > 1 ? std::atoi(argv[1]) : 50000;
  // Bounds outside +-2^30 (Huub passes 64-bit bounds) must come back unchanged.
  {
    Case c;
    c.n = 2;
    c.energy = {6, 4};
    c.bounds = {0, std::int64_t{1} << 40, 0, 5, 0, 9, 1, 6, 1, 6, 0, 5, 0, 9, 1, 4, 1, 4};
    if (call(c, c.bounds) != c.bounds || call(c, c.bounds, true) != c.bounds) {
      std::printf("FAIL: a bound beyond 2^30 must leave the bounds unchanged\n");
      return 1;
    }
  }
  std::mt19937_64 rng(20261203);
  int cases = 0, feasible = 0, infeasible = 0, unsound = 0;
  // Per mode (0 exact, 1 weak): infeasible cases detected, bounds moved, bounds at the hull.
  int detected[2] = {0, 0};
  long bounds_total = 0, bounds_tight[2] = {0, 0}, bounds_moved[2] = {0, 0};
  while (cases < wanted) {
    Case c = random_case(rng);
    std::vector<std::int64_t> h;
    bool too_big = false;
    const bool any = hull(c, c.bounds, h, too_big);
    if (too_big) continue;
    ++cases;
    if (any) {
      ++feasible;
      bounds_total += static_cast<long>(h.size());
    } else {
      ++infeasible;
    }
    for (int mode = 0; mode < 2; ++mode) {
      const bool weak = mode == 1;
      const auto first = call(c, c.bounds, weak);
      // The solvers call the propagator again while it changes bounds; the
      // strength is measured at that fixpoint.
      auto out = first;
      for (int k = 0; k < 100 && !failed(out); ++k) {
        auto next = call(c, out, weak);
        if (next == out) break;
        out = std::move(next);
      }
      if (!any) {
        if (failed(out)) ++detected[mode];
        continue;
      }
      // Sound: no failure, and the output contains the hull. Again on its output.
      const auto again = call(c, out, weak);
      for (const std::vector<std::int64_t>* res : {&first, static_cast<const std::vector<std::int64_t>*>(&out), &again}) {
        bool ok = !failed(*res);
        for (std::size_t k = 0; ok && k < h.size(); k += 2) {
          ok = (*res)[k] <= h[k] && (*res)[k + 1] >= h[k + 1];
        }
        if (!ok) {
          if (++unsound <= 5) {
            std::printf("UNSOUND case (%s): n=%d energies:", weak ? "weak" : "exact", c.n);
            for (Int e : c.energy) std::printf(" %lld", static_cast<long long>(e));
            std::printf("\n  in   :");
            for (auto v : c.bounds) std::printf(" %lld", static_cast<long long>(v));
            std::printf("\n  out  :");
            for (auto v : *res) std::printf(" %lld", static_cast<long long>(v));
            std::printf("\n  hull :");
            for (auto v : h) std::printf(" %lld", static_cast<long long>(v));
            std::printf("\n");
          }
          break;
        }
      }
      for (std::size_t k = 0; k < h.size(); ++k) {
        if (out[k] == h[k]) ++bounds_tight[mode];
        if (out[k] != c.bounds[k]) ++bounds_moved[mode];
      }
    }
  }
  std::printf("cases %d: %d feasible, %d infeasible\n", cases, feasible, infeasible);
  for (int mode = 0; mode < 2; ++mode) {
    std::printf("%-5s: detects %d of %d infeasible; on feasible cases moves %ld of %ld bounds, %ld at the hull\n",
                mode == 0 ? "exact" : "weak", detected[mode], infeasible, bounds_moved[mode], bounds_total,
                bounds_tight[mode]);
  }

  // A size mismatch must leave the bounds unchanged.
  {
    Case c = random_case(rng);
    std::vector<std::int64_t> in = c.bounds;
    in.push_back(0);
    in.push_back(0);
    const auto out = call(c, in);
    if (out != in) {
      std::printf("size mismatch changed the bounds\n");
      ++unsound;
    }
  }

  // Timing on resources of model size: n tasks with all bounds wide open.
  for (int n : {8, 12, 16, 24, 30}) {
    Case c;
    c.n = n;
    Int total = 0;
    for (int i = 0; i < n; ++i) {
      static const Int energies[] = {12, 18, 20, 24, 30, 36, 16, 8};
      c.energy.push_back(energies[i % 8]);
      total += c.energy.back();
    }
    const Int width = 16, horizon = total / width + 8;
    c.bounds.assign(2 * (1 + 4 * n), 0);
    c.bounds[0] = c.bounds[1] = width;
    std::vector<std::int64_t> in = c.bounds;
    const blackbox::Output bounds(in.data(), in.size());
    for (int i = 0; i < n; ++i) {
      const Int e = c.energy[i];
      Data::start(bounds, i).set_lb(0);
      Data::start(bounds, i).set_ub(horizon - 1);
      Data::end(bounds, i).set_lb(1);
      Data::end(bounds, i).set_ub(horizon);
      Data::duration(bounds, i).set_lb(1);
      Data::duration(bounds, i).set_ub(e);
      Data::height(bounds, i).set_lb(1);
      Data::height(bounds, i).set_ub(std::min(e, width));
    }
    // Fix the first half of the tasks to make the profile non-trivial.
    for (int i = 0; i < n / 2; ++i) {
      Data::start(bounds, i).set_ub(2 * i);
      Data::start(bounds, i).set_lb(2 * i);
    }
    const auto start = std::chrono::steady_clock::now();
    const int reps = 2000;
    std::vector<std::int64_t> out;
    for (int r = 0; r < reps; ++r) out = call(c, in);
    const double us =
        std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - start).count() / reps;
    std::printf("timing n=%2d: %.1f us per call (including fzn_init)\n", n, us);
  }

  if (unsound > 0) {
    std::printf("FAILED: %d unsound results\n", unsound);
    return 1;
  }
  std::printf("OK\n");
  return 0;
}
