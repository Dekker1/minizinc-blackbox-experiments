// Energetic reasoning with exact task energies, for MiniZinc's blackbox_dll
// interface (MiniZinc 2.11).
//
// One instance propagates one cumulative resource. Task i has a start S_i, an
// end C_i = S_i + D_i, a duration D_i and a height H_i with D_i * H_i = E_i,
// where the energy E_i is a constant. The capacity K is a variable; only its
// upper bound limits the tasks, and the propagator raises its lower bound.
//
// fzn_init receives two or three arguments (models/energy-bb.mzn):
//   n_tasks, the comma-separated energies E_1..E_n, and optionally "weak".
// In weak mode the propagator forgets the energies and treats task i as
// lb(D_i) * lb(H_i), as a standard cumulative does: the same windows and the
// same rules, but without the exact energy. It is the ablation that separates
// energetic reasoning from the exact energy.
//
// Each call gets one [lb, ub] pair per variable, in this order (the views of
// ../../common/blackbox/bounds.hpp index them):
//   K, then for each task i: S_i, C_i, D_i, H_i
// and writes the same layout back.
//
// The propagation works on the set of durations still possible for each task:
// the divisors d of E_i with d and E_i / d inside the bounds of D_i and H_i,
// E_i / d <= ub(K), and a start range [lo_d, hi_d] that fits the start and end
// bounds. Then, in one round per call (see kRounds below):
//
//   1. Energy. For every window [a, b) with a in {est, lst} and b in
//      {ect, lct} of the tasks, the least energy task i must spend inside it is
//      min over its durations d of (E_i / d) * min(overlap(lo_d), overlap(hi_d)),
//      the overlap of [s, s + d) with [a, b). The overlap is unimodal in s,
//      so the minimum over [lo_d, hi_d] is at an end. Exact, not lb(D)*lb(H).
//   2. Overload. If the energies in a window exceed ub(K) * (b - a), fail.
//      Otherwise lb(K) >= ceil(energy / (b - a)).
//   3. Starts. With m = floor(available_without_i / (E_i / d)), every start
//      s in [a + m - d + 1, b - m - 1] puts more than m time units of task i
//      in the window, so it is impossible for duration d. lo_d is pushed up
//      and hi_d down past such intervals. A duration whose range empties is
//      dropped, which also tightens the duration and height bounds.
//
// One round is O(n^3 k) for n tasks with at most k possible durations each:
// O(n^2) windows, n tasks, k durations. The start pruning revisits windows
// until no interval moves a start, which is a small number of passes in
// practice. For the instance sizes here (n <= 16, k <= 6) a call takes a few
// microseconds to a few hundred microseconds.
//
// The function is pure: it reads only the input bounds and the immutable
// energies. A failure is reported as an empty interval on S_1.

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace {

using Int = std::int64_t;

struct Data {
  int n = 0;
  bool weak = false;
  std::vector<Int> energy;                // E_i
  std::vector<std::vector<Int>> divisors;  // ascending divisors of E_i

  // The variables of a call, by position (see the file comment).
  static std::size_t capacity_var() { return 0; }
  static std::size_t start_var(int i) { return 1 + 4 * static_cast<std::size_t>(i); }
  static std::size_t end_var(int i) { return start_var(i) + 1; }
  static std::size_t duration_var(int i) { return start_var(i) + 2; }
  static std::size_t height_var(int i) { return start_var(i) + 3; }
  std::size_t variables() const { return 1 + 4 * static_cast<std::size_t>(n); }

  // The bounds of those variables in an Input or an Output.
  template <class View> static auto capacity(const View& v) { return v[capacity_var()]; }
  template <class View> static auto start(const View& v, int i) { return v[start_var(i)]; }
  template <class View> static auto end(const View& v, int i) { return v[end_var(i)]; }
  template <class View> static auto duration(const View& v, int i) { return v[duration_var(i)]; }
  template <class View> static auto height(const View& v, int i) { return v[height_var(i)]; }
};

std::shared_ptr<const Data> parse_data(const char** args, std::size_t args_size) {
  if (args_size != 2 && args_size != 3) throw std::invalid_argument("energy_bb: expected two or three arguments");
  auto data = std::make_shared<Data>();
  if (args_size == 3) {
    if (std::string(args[2]) != "weak") throw std::invalid_argument("energy_bb: third argument must be weak");
    data->weak = true;
  }
  data->n = std::stoi(args[0]);
  std::stringstream stream(args[1]);
  std::string token;
  while (std::getline(stream, token, ',')) data->energy.push_back(std::stoll(token));
  if (data->n < 1 || data->energy.size() != static_cast<std::size_t>(data->n)) {
    throw std::invalid_argument("energy_bb: energy count does not match n_tasks");
  }
  for (Int e : data->energy) {
    if (e < 1 || e > (Int{1} << 30)) throw std::invalid_argument("energy_bb: energy out of range");
    std::vector<Int> divs;
    for (Int d = 1; d <= e; ++d) {
      if (e % d == 0) divs.push_back(d);
    }
    data->divisors.push_back(std::move(divs));
  }
  return data;
}

struct Instance {
  std::shared_ptr<const Data> data;
};

// Number of fzn_blackbox calls in this process. With ENERGY_BB_STATS set in
// the environment, the count is written to stderr when the library unloads.
std::atomic<long long> call_count{0};
std::atomic<long long> round_count{0};    // propagation rounds over all calls
std::atomic<long long> window_count{0};   // windows evaluated over all rounds
std::atomic<long long> tight_count{0};    // tight windows over all rounds
struct CallReport {
  ~CallReport() {
    if (std::getenv("ENERGY_BB_STATS") != nullptr) {
      std::fprintf(stderr, "energy_bb calls=%lld rounds=%lld windows=%lld tight=%lld\n", call_count.load(),
                   round_count.load(), window_count.load(), tight_count.load());
    }
  }
} call_report;

// One possible duration of a task and the start range it allows.
struct Option {
  Int d;   // duration
  Int r;   // height E / d
  Int lo;  // earliest start with this duration
  Int hi;  // latest start with this duration
};

struct Task {
  Int energy;
  std::vector<Option> options;
  Int est() const {
    Int v = options[0].lo;
    for (const Option& o : options) v = std::min(v, o.lo);
    return v;
  }
  Int lst() const {
    Int v = options[0].hi;
    for (const Option& o : options) v = std::max(v, o.hi);
    return v;
  }
  Int ect() const {
    Int v = options[0].lo + options[0].d;
    for (const Option& o : options) v = std::min(v, o.lo + o.d);
    return v;
  }
  Int lct() const {
    Int v = options[0].hi + options[0].d;
    for (const Option& o : options) v = std::max(v, o.hi + o.d);
    return v;
  }
};

Int overlap(Int s, Int d, Int a, Int b) { return std::max<Int>(0, std::min(b, s + d) - std::max(a, s)); }

// Least energy of the task inside [a, b) over all its options.
Int min_energy(const Task& t, Int a, Int b) {
  Int best = -1;
  for (const Option& o : t.options) {
    const Int e = o.r * std::min(overlap(o.lo, o.d, a, b), overlap(o.hi, o.d, a, b));
    if (best < 0 || e < best) best = e;
  }
  return best;
}

Int ceil_div(Int x, Int y) { return x >= 0 ? (x + y - 1) / y : -((-x) / y); }

struct Window {
  Int a, b;
  Int slack;  // ub(K) * (b - a) - sum of least energies
};

// Rounds of window computation and pruning per call. Gecode calls the
// propagator again while it changes bounds (the blackbox propagator always
// reports ES_NOFIX), so one round per call reaches the same fixpoint. In
// Chuffed the node counts with one round matched those with up to 64 rounds
// on the instances tried (free-9: 4,530 against 4,493 nodes). Iterating inside the call cost
// 2.3 rounds per call on the scheduling instances and gave Gecode 1.7 times
// fewer nodes per second (the showcase study's energy/PROGRESS.md, 2026-12-03).
constexpr int kRounds = 1;

// The propagation proper. Returns false on failure; otherwise tasks and
// capacity_lb hold the tightened state.
bool propagate(std::vector<Task>& tasks, Int capacity_ub, Int& capacity_lb) {
  const int n = static_cast<int>(tasks.size());
  std::vector<Int> starts, ends;
  std::vector<Window> windows;
  std::vector<Int> own;  // own[i * |windows| + w] = least energy of i in window w
  std::vector<std::size_t> tight;  // windows where some start could be pruned
  std::vector<Int> task_est(n), task_lct(n);
  for (int round = 0; round < kRounds; ++round) {
    // Windows from the current task bounds.
    starts.clear();
    ends.clear();
    for (const Task& t : tasks) {
      starts.push_back(t.est());
      starts.push_back(t.lst());
      ends.push_back(t.ect());
      ends.push_back(t.lct());
      // No task can be taller than the capacity.
      Int lowest = t.options[0].r;
      for (const Option& o : t.options) lowest = std::min(lowest, o.r);
      capacity_lb = std::max(capacity_lb, lowest);
    }
    std::sort(starts.begin(), starts.end());
    starts.erase(std::unique(starts.begin(), starts.end()), starts.end());
    std::sort(ends.begin(), ends.end());
    ends.erase(std::unique(ends.begin(), ends.end()), ends.end());
    windows.clear();
    for (Int a : starts) {
      for (Int b : ends) {
        if (a < b) windows.push_back({a, b, 0});
      }
    }
    const std::size_t nw = windows.size();
    own.assign(static_cast<std::size_t>(n) * nw, 0);

    // Energy and overload. A task whose [est, lct) misses the window has no
    // energy in it, which saves the loop over its options.
    for (int i = 0; i < n; ++i) {
      task_est[i] = tasks[i].est();
      task_lct[i] = tasks[i].lct();
    }
    Int largest_energy = 0;  // the largest r * d over all options
    for (const Task& t : tasks) {
      for (const Option& o : t.options) largest_energy = std::max(largest_energy, o.r * o.d);
    }
    tight.clear();
    for (std::size_t w = 0; w < nw; ++w) {
      Window& win = windows[w];
      Int total = 0;
      for (int i = 0; i < n; ++i) {
        const Int e = (task_lct[i] <= win.a || task_est[i] >= win.b) ? 0 : min_energy(tasks[i], win.a, win.b);
        own[static_cast<std::size_t>(i) * nw + w] = e;
        total += e;
      }
      const Int length = win.b - win.a;
      capacity_lb = std::max(capacity_lb, ceil_div(total, length));
      win.slack = capacity_ub * length - total;
      // Start pruning needs m = (slack + own) / r < d, so slack < r * d.
      if (win.slack < largest_energy) tight.push_back(w);
    }
    round_count.fetch_add(1, std::memory_order_relaxed);
    window_count.fetch_add(static_cast<long long>(nw), std::memory_order_relaxed);
    tight_count.fetch_add(static_cast<long long>(tight.size()), std::memory_order_relaxed);
    if (capacity_lb > capacity_ub) return false;

    // Start pruning, per task and duration.
    bool changed = false;
    for (int i = 0; i < n; ++i) {
      Task& t = tasks[i];
      std::vector<Option> kept;
      for (Option o : t.options) {
        // Push lo up and hi down past forbidden start intervals.
        for (std::size_t pass = 0; pass <= tight.size() && o.lo <= o.hi; ++pass) {
          bool moved = false;
          for (std::size_t tw = 0; tw < tight.size() && o.lo <= o.hi; ++tw) {
            const std::size_t w = tight[tw];
            const Window& win = windows[w];
            if (o.r == 0) break;  // a task without height uses no capacity
            const Int available = win.slack + own[static_cast<std::size_t>(i) * nw + w];
            const Int m = available / o.r;
            if (m >= o.d || m >= win.b - win.a) continue;
            const Int first = win.a + m - o.d + 1;
            const Int last = win.b - m - 1;
            if (o.lo >= first && o.lo <= last) {
              o.lo = last + 1;
              moved = true;
            }
            if (o.hi >= first && o.hi <= last) {
              o.hi = first - 1;
              moved = true;
            }
          }
          if (!moved) break;
        }
        if (o.lo <= o.hi) kept.push_back(o);
        const Option& old = *std::find_if(t.options.begin(), t.options.end(),
                                          [&](const Option& x) { return x.d == o.d; });
        if (o.lo != old.lo || o.hi != old.hi) changed = true;
      }
      if (kept.empty()) return false;
      if (kept.size() != t.options.size()) changed = true;
      t.options = std::move(kept);
    }
    if (!changed) break;
  }
  return true;
}

void fail(const blackbox::Input& in, const blackbox::Output& out) {
  Data::start(out, 0).set_lb(Data::start(in, 0).ub() + 1);
}

// Weak mode: each task is a single option with duration lb(D) and height
// lb(H), started anywhere in [est, min(lst, lct - lb(D))]. A task that runs
// longer or higher only covers more of any window, so the energies are lower
// bounds and the pruned start bounds are sound. Durations and heights are not
// pruned, and ends only through the start bounds.
void run_weak(const Data& g, const blackbox::Input& in, const blackbox::Output& out, std::vector<Task>& tasks,
              Int capacity_ub, Int capacity_lb) {
  for (int i = 0; i < g.n; ++i) {
    const Int est = Data::start(in, i).lb(), lst = Data::start(in, i).ub();
    const Int lct = Data::end(in, i).ub();
    const Int d = std::max<Int>(Data::duration(in, i).lb(), 1), r = std::max<Int>(Data::height(in, i).lb(), 0);
    tasks[i].energy = d * r;
    const Int hi = std::min(lst, lct - d);
    if (est > hi) return fail(in, out);
    tasks[i].options.push_back({d, r, est, hi});
  }
  if (!propagate(tasks, capacity_ub, capacity_lb)) return fail(in, out);
  Data::capacity(out).tighten_lb(capacity_lb);
  for (int i = 0; i < g.n; ++i) {
    const Option& o = tasks[i].options.front();
    Data::start(out, i).tighten_lb(o.lo);
    Data::start(out, i).tighten_ub(o.hi);
    Data::end(out, i).tighten_lb(o.lo + o.d);
    Data::end(out, i).tighten_ub(o.hi + Data::duration(in, i).ub());
  }
}

void run(const Data& g, const blackbox::Input& in, const blackbox::Output& out) {
  const Int capacity_ub = Data::capacity(in).ub();
  Int capacity_lb = std::max<Int>(Data::capacity(in).lb(), 0);
  if (capacity_ub < 1) return;  // nothing to say about a resource without capacity
  std::vector<Task> tasks(g.n);
  if (g.weak) return run_weak(g, in, out, tasks, capacity_ub, capacity_lb);
  for (int i = 0; i < g.n; ++i) {
    const Int est = Data::start(in, i).lb(), lst = Data::start(in, i).ub();
    const Int ect = Data::end(in, i).lb(), lct = Data::end(in, i).ub();
    const Int d_lb = Data::duration(in, i).lb(), d_ub = Data::duration(in, i).ub();
    const Int h_lb = Data::height(in, i).lb(), h_ub = Data::height(in, i).ub();
    Task& t = tasks[i];
    t.energy = g.energy[i];
    for (Int d : g.divisors[i]) {
      const Int r = t.energy / d;
      if (d < d_lb || d > d_ub || r < h_lb || r > h_ub || r > capacity_ub) continue;
      const Int lo = std::max(est, ect - d);
      const Int hi = std::min(lst, lct - d);
      if (lo <= hi) t.options.push_back({d, r, lo, hi});
    }
    if (t.options.empty()) return fail(in, out);
  }
  if (!propagate(tasks, capacity_ub, capacity_lb)) return fail(in, out);

  Data::capacity(out).tighten_lb(capacity_lb);
  for (int i = 0; i < g.n; ++i) {
    const Task& t = tasks[i];
    Int d_min = t.options.front().d, d_max = t.options.back().d;  // options keep divisor order
    Data::start(out, i).tighten_lb(t.est());
    Data::start(out, i).tighten_ub(t.lst());
    Data::end(out, i).tighten_lb(t.ect());
    Data::end(out, i).tighten_ub(t.lct());
    Data::duration(out, i).tighten_lb(d_min);
    Data::duration(out, i).tighten_ub(d_max);
    Data::height(out, i).tighten_lb(t.energy / d_max);
    Data::height(out, i).tighten_ub(t.energy / d_min);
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
    return new Instance{parse_data(args, args_size)};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    return new Instance{static_cast<Instance*>(instance)->data};
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  delete static_cast<Instance*>(instance);
}

// Without valid instance data or matching sizes the bounds are returned
// unchanged, which is always sound.
FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(
    void* instance,
    const std::int64_t* int_in, std::size_t int_in_size,
    const double* /*float_in*/, std::size_t /*float_in_size*/,
    std::int64_t* int_out, std::size_t int_out_size,
    double* /*float_out*/, std::size_t /*float_out_size*/) noexcept {
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  call_count.fetch_add(1, std::memory_order_relaxed);
  if (instance == nullptr) return;
  const Data& data = *static_cast<Instance*>(instance)->data;
  const std::size_t size = 2 * data.variables();
  if (in.size() != size || out.size() != size) return;
  // Products such as ub(K) * window length must not overflow. Huub passes
  // 64-bit bounds for variables without a declared domain; with any bound
  // outside +-2^30 the bounds are returned unchanged, which is sound.
  constexpr std::int64_t kLimit = std::int64_t{1} << 30;
  for (std::size_t k = 0; k < in.size(); ++k) {
    if (in.data()[k] > kLimit || in.data()[k] < -kLimit) return;
  }
  try {
    run(data, in, out);
  } catch (...) {
    out.copy_from(in);
  }
}

}  // extern "C"
