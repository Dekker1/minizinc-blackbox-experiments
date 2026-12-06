// Unit test of the network bounds (blackboxes/nn_core.hpp).
//
//   test_nn <network.txt> <samples.csv> [boxes per class]
//
// 1. forward() reproduces the Python integer network on the sample points.
// 2. Folding: the network with the ambient temperature folded into the
//    layer-1 bias (four inputs, as the models pass it) agrees with the
//    original on random points.
// 3. Static bounds and elimination: for random "static boxes" (the box the
//    model can ever pass at one step), exact pre-activation bounds are found
//    by enumeration, the network is re-parsed with them, and the pruned
//    network must agree with the original on every point of the static box.
// 4. On random sub-boxes, every bound method contains the exact output of
//    every point (or of 200 random points), the linear bounds lie inside the
//    interval bounds, and point boxes give the exact output. Done for the
//    plain folded network and for the pruned one.
// 5. propagate(), every mode: every changed bound follows from the
//    explanation Chuffed builds for it (checked by enumeration), so no
//    solution is lost.
// 6. Prints mean output-bound widths per method and box class.
//
// Exits non-zero on the first violated checks.

#include "../blackboxes/nn_core.hpp"

#include <cstdio>
#include <fstream>
#include <limits>
#include <iostream>
#include <random>
#include <sstream>
#include <string>
#include <vector>

using nnbb::i64;
using nnbb::Interval;

namespace {

// Training box of the four step inputs (theta, level, fan, activity) and the
// ambient temperature (train/train_nets.py).
const i64 kLo[5] = {150, 0, 0, 40, 150};
const i64 kHi[5] = {950, 20, 10, 100, 400};

int failures = 0;

void fail(const std::string& what) {
  std::cerr << "FAIL: " << what << "\n";
  if (++failures > 10) std::exit(1);
}

std::string box_text(const std::vector<i64>& lo, const std::vector<i64>& hi) {
  std::ostringstream out;
  for (std::size_t i = 0; i < lo.size(); ++i) out << "[" << lo[i] << "," << hi[i] << "]";
  return out.str();
}

template <typename F>
bool for_each_point(const std::vector<i64>& lo, const std::vector<i64>& hi, i64 limit, F f) {
  for (std::size_t i = 0; i < lo.size(); ++i)
    if (lo[i] > hi[i]) return true;
  i64 count = 1;
  for (std::size_t i = 0; i < lo.size(); ++i) {
    count *= hi[i] - lo[i] + 1;
    if (count > limit) return false;
  }
  std::vector<i64> x = lo;
  while (true) {
    f(x.data());
    std::size_t i = 0;
    while (i < x.size() && x[i] == hi[i]) {
      x[i] = lo[i];
      ++i;
    }
    if (i == x.size()) break;
    ++x[i];
  }
  return true;
}

struct Width {
  double sum = 0;
  int count = 0;
  void add(const Interval& r) {
    sum += static_cast<double>(r.hi - r.lo);
    ++count;
  }
  double mean() const { return count ? sum / count : 0; }
};

// Raw (unpruned) network, read from the text format, so that the test can
// write folded and bounded variants.
struct Raw {
  int n_in, L, H, s_out;
  std::vector<int> s;
  std::vector<std::vector<i64>> w, b;  // per layer
  std::vector<i64> w_out;
  i64 b_out;

  static Raw read(const std::string& text) {
    std::vector<i64> v;
    std::stringstream stream(text);
    std::string token;
    while (std::getline(stream, token, ',')) v.push_back(std::stoll(token));
    std::size_t p = 0;
    Raw r;
    r.n_in = static_cast<int>(v[p++]);
    r.L = static_cast<int>(v[p++]);
    r.H = static_cast<int>(v[p++]);
    for (int k = 0; k < r.L; ++k) r.s.push_back(static_cast<int>(v[p++]));
    r.s_out = static_cast<int>(v[p++]);
    for (int k = 0; k < r.L; ++k) {
      const int in = k == 0 ? r.n_in : r.H;
      r.w.emplace_back(v.begin() + p, v.begin() + p + in * r.H);
      p += in * r.H;
      r.b.emplace_back(v.begin() + p, v.begin() + p + r.H);
      p += r.H;
    }
    r.w_out.assign(v.begin() + p, v.begin() + p + r.H);
    p += r.H;
    r.b_out = v[p++];
    return r;
  }

  // Ambient (the last input) folded into the layer-1 bias.
  Raw fold(i64 ambient) const {
    Raw r = *this;
    r.n_in = n_in - 1;
    std::vector<i64> w0;
    for (int j = 0; j < H; ++j) {
      for (int i = 0; i < n_in - 1; ++i) w0.push_back(w[0][j * n_in + i]);
      r.b[0][j] += w[0][j * n_in + n_in - 1] * ambient;
    }
    r.w[0] = w0;
    return r;
  }

  std::string text(const std::vector<std::vector<i64>>* zlo = nullptr,
                   const std::vector<std::vector<i64>>* zhi = nullptr) const {
    std::vector<i64> v{n_in, L, H};
    for (int x : s) v.push_back(x);
    v.push_back(s_out);
    for (int k = 0; k < L; ++k) {
      v.insert(v.end(), w[k].begin(), w[k].end());
      v.insert(v.end(), b[k].begin(), b[k].end());
    }
    v.insert(v.end(), w_out.begin(), w_out.end());
    v.push_back(b_out);
    v.push_back(zlo ? 1 : 0);
    if (zlo) {
      for (const auto& l : *zlo) v.insert(v.end(), l.begin(), l.end());
      for (const auto& l : *zhi) v.insert(v.end(), l.begin(), l.end());
    }
    std::ostringstream out;
    for (std::size_t k = 0; k < v.size(); ++k) out << (k ? "," : "") << v[k];
    return out.str();
  }

  // Pre-activations of every neuron at one point.
  void pre(const i64* x, std::vector<std::vector<i64>>& z) const {
    std::vector<i64> in(x, x + n_in), out;
    z.assign(L, std::vector<i64>(H));
    for (int k = 0; k < L; ++k) {
      const int nin = k == 0 ? n_in : H;
      out.assign(H, 0);
      for (int j = 0; j < H; ++j) {
        i64 a = b[k][j];
        for (int i = 0; i < nin; ++i) a += w[k][j * nin + i] * in[i];
        z[k][j] = a;
        out[j] = nnbb::act(a, s[k]);
      }
      in.swap(out);
    }
  }
};

// Bounds of the four inputs of a random static box: what the model gives one
// step (theta in [theta_lo, theta_max], level and fan over a range, activity
// over a range of job activities).
void random_static_box(std::mt19937_64& rng, std::vector<i64>& lo, std::vector<i64>& hi) {
  const i64 theta_w = std::uniform_int_distribution<i64>(10, 80)(rng);
  lo = {std::uniform_int_distribution<i64>(450, 800)(rng), 0, 0, std::uniform_int_distribution<i64>(40, 80)(rng)};
  hi = {lo[0] + theta_w, std::uniform_int_distribution<i64>(5, 20)(rng), std::uniform_int_distribution<i64>(3, 10)(rng),
        lo[3] + std::uniform_int_distribution<i64>(0, 20)(rng)};
}

void random_sub_box(std::mt19937_64& rng, const std::vector<i64>& slo, const std::vector<i64>& shi, double frac,
                    std::vector<i64>& lo, std::vector<i64>& hi) {
  lo.resize(slo.size());
  hi.resize(slo.size());
  for (std::size_t i = 0; i < slo.size(); ++i) {
    const i64 range = shi[i] - slo[i];
    const i64 width = static_cast<i64>(frac * static_cast<double>(range) + 0.5);
    lo[i] = std::uniform_int_distribution<i64>(slo[i], shi[i] - width)(rng);
    hi[i] = lo[i] + width;
  }
}

void check_bounds(const nnbb::Net& net, const std::vector<i64>& lo, const std::vector<i64>& hi, std::mt19937_64& rng,
                  bool point, Width& wi, Width& wl, const char* label) {
  const Interval ri = net.bounds_interval(lo.data(), hi.data());
  const Interval rl = net.bounds_linear(lo.data(), hi.data());
  wi.add(ri);
  wl.add(rl);
  if (rl.lo < ri.lo || rl.hi > ri.hi) fail(std::string(label) + ": linear wider than interval on " + box_text(lo, hi));
  Interval exact{INT64_MAX, INT64_MIN};
  auto check = [&](const i64* x) {
    const i64 y = net.forward(x);
    exact.lo = std::min(exact.lo, y);
    exact.hi = std::max(exact.hi, y);
    if (y < ri.lo || y > ri.hi) fail(std::string(label) + ": interval misses a point in " + box_text(lo, hi));
    if (y < rl.lo || y > rl.hi) fail(std::string(label) + ": linear misses a point in " + box_text(lo, hi));
  };
  if (!for_each_point(lo, hi, 20000, check)) {
    std::vector<i64> x(lo.size());
    for (int k = 0; k < 200; ++k) {
      for (std::size_t i = 0; i < lo.size(); ++i) x[i] = std::uniform_int_distribution<i64>(lo[i], hi[i])(rng);
      check(x.data());
    }
  } else if (point && (rl.lo != exact.lo || rl.hi != exact.hi)) {
    fail(std::string(label) + ": point box not exact on " + box_text(lo, hi));
  }
}

struct Mode {
  const char* name;
  nnbb::Method method;
  nnbb::Tighten tighten;
};
const Mode kModes[] = {{"interval", nnbb::Method::Interval, nnbb::Tighten::None},
                       {"linear", nnbb::Method::Linear, nnbb::Tighten::None},
                       {"linear-back", nnbb::Method::Linear, nnbb::Tighten::Back}};

// Checks one propagate() call against the explanation of every change: the
// bounds of variables before it in the list as returned, its own and later
// ones as given (its own new lower bound for an upper-bound change).
// Returns {points kept, solutions} for the strength statistics.
std::pair<long long, long long> check_propagate(const nnbb::Net& net, const Mode& mode, const std::vector<i64>& before) {
  const int n = net.n_in;
  std::vector<i64> after = before;
  nnbb::propagate(net, mode.method, mode.tighten, blackbox::Output(after.data(), after.size()));
  auto explanation_box = [&](int i, int side, std::vector<i64>& lo, std::vector<i64>& hi) {
    for (int j = 0; j < n; ++j) {
      const auto& src = j < i ? after : before;
      lo[j] = src[2 * (j + 1)];
      hi[j] = src[2 * (j + 1) + 1];
    }
    if (side == 1 && i >= 0) lo[i] = after[2 * (i + 1)];
  };
  std::vector<i64> lo(n), hi(n);
  long long solutions = 0;
  explanation_box(-1, 0, lo, hi);
  for_each_point(lo, hi, 2000000, [&](const i64* x) {
    const i64 y = net.forward(x);
    if ((after[0] > before[0] && y < after[0]) || (after[1] < before[1] && y > after[1])) {
      fail(std::string(mode.name) + ": output bound not implied by the input bounds on " + box_text(lo, hi));
    }
    if (y >= before[0] && y <= before[1]) ++solutions;
  });
  if (after[0] > after[1]) {
    if (solutions > 0) fail(std::string(mode.name) + ": failed with solutions on " + box_text(lo, hi));
    return {0, solutions};
  }
  for (int i = 0; i < n; ++i) {
    for (int side = 0; side < 2; ++side) {
      const i64 old_bound = before[2 * (i + 1) + side];
      const i64 new_bound = after[2 * (i + 1) + side];
      if (old_bound == new_bound) continue;
      explanation_box(i, side, lo, hi);
      for_each_point(lo, hi, 2000000, [&](const i64* x) {
        const i64 y = net.forward(x);
        if (y < after[0] || y > after[1]) return;
        if ((side == 0 && x[i] < new_bound) || (side == 1 && x[i] > new_bound)) {
          fail(std::string(mode.name) + ": input bound not implied by its explanation on " + box_text(lo, hi));
        }
      });
    }
  }
  long long kept = 0;
  for (int j = 0; j < n; ++j) {
    lo[j] = after[2 * (j + 1)];
    hi[j] = after[2 * (j + 1) + 1];
  }
  for_each_point(lo, hi, 2000000, [&](const i64*) { ++kept; });
  return {kept, solutions};
}

}  // namespace

int main(int argc, char** argv) {
  if (argc < 3) {
    std::cerr << "usage: test_nn network.txt samples.csv [boxes]\n";
    return 2;
  }
  std::ifstream net_file(argv[1]);
  std::string text;
  std::getline(net_file, text);
  const Raw raw = Raw::read(text);
  const nnbb::Net net = nnbb::Net::parse(text);
  const int boxes = argc > 3 ? std::stoi(argv[3]) : 300;
  std::printf("network %s: %d hidden layers of %d\n", argv[1], raw.L, raw.H);

  // 1. Agreement with the Python integer network.
  std::ifstream samples(argv[2]);
  std::string line;
  int checked = 0;
  while (std::getline(samples, line)) {
    if (line.empty()) continue;
    std::vector<i64> v;
    std::stringstream stream(line);
    std::string token;
    while (std::getline(stream, token, ',')) v.push_back(std::stoll(token));
    if (net.forward(v.data()) != v[5]) fail("forward differs from Python on " + line);
    ++checked;
  }
  std::printf("forward: %d sample points agree with the Python network\n", checked);

  std::mt19937_64 rng(12345);

  // 2. Folding the ambient temperature.
  for (int k = 0; k < 200; ++k) {
    std::vector<i64> x(5);
    for (int i = 0; i < 5; ++i) x[i] = std::uniform_int_distribution<i64>(kLo[i], kHi[i])(rng);
    const nnbb::Net folded = nnbb::Net::parse(raw.fold(x[4]).text());
    if (folded.forward(x.data()) != net.forward(x.data())) fail("folded network differs");
  }
  std::printf("fold: the folded network agrees on 200 points\n");

  // 3 and 4. Static boxes, elimination, bounds on sub-boxes.
  const char* class_name[] = {"point", "narrow (10%)", "medium (40%)", "full static box"};
  const double class_frac[] = {0.0, 0.10, 0.40, 1.0};
  Width wi_plain[4], wl_plain[4], wi_pruned[4], wl_pruned[4];
  long long removed = 0, total = 0;
  const int n_static = std::max(10, boxes / 10);
  std::vector<std::pair<nnbb::Net, std::pair<std::vector<i64>, std::vector<i64>>>> pruned_nets;
  for (int sb = 0; sb < n_static; ++sb) {
    std::vector<i64> slo, shi;
    random_static_box(rng, slo, shi);
    const i64 ambient = std::uniform_int_distribution<i64>(kLo[4], kHi[4])(rng);
    const Raw f = raw.fold(ambient);
    std::vector<std::vector<i64>> zlo(f.L, std::vector<i64>(f.H, INT64_MAX)),
        zhi(f.L, std::vector<i64>(f.H, INT64_MIN)), z;
    for_each_point(slo, shi, 100000000, [&](const i64* x) {
      f.pre(x, z);
      for (int k = 0; k < f.L; ++k)
        for (int j = 0; j < f.H; ++j) {
          zlo[k][j] = std::min(zlo[k][j], z[k][j]);
          zhi[k][j] = std::max(zhi[k][j], z[k][j]);
        }
    });
    const nnbb::Net plain = nnbb::Net::parse(f.text());
    const nnbb::Net pruned = nnbb::Net::parse(f.text(&zlo, &zhi));
    removed += pruned.removed;
    total += f.L * f.H;
    for_each_point(slo, shi, 100000000, [&](const i64* x) {
      if (pruned.forward(x) != plain.forward(x)) fail("pruned network differs on the static box " + box_text(slo, shi));
    });
    for (int cls = 0; cls < 4; ++cls) {
      for (int b = 0; b < boxes / n_static + 1; ++b) {
        std::vector<i64> lo, hi;
        random_sub_box(rng, slo, shi, class_frac[cls], lo, hi);
        check_bounds(plain, lo, hi, rng, cls == 0, wi_plain[cls], wl_plain[cls], "plain");
        check_bounds(pruned, lo, hi, rng, cls == 0, wi_pruned[cls], wl_pruned[cls], "pruned");
      }
    }
    pruned_nets.push_back({pruned, {slo, shi}});
  }
  std::printf("eliminate: %lld of %lld neurons removed on %d static boxes; pruned networks exact on every point\n",
              removed, total, n_static);
  std::printf("\nmean output-bound width (0.1 degC) on sub-boxes of static boxes\n");
  std::printf("%-16s %9s %9s %9s %9s\n", "box class", "IBP", "linear", "IBP+stat", "lin+stat");
  for (int cls = 0; cls < 4; ++cls) {
    std::printf("%-16s %9.1f %9.1f %9.1f %9.1f\n", class_name[cls], wi_plain[cls].mean(), wl_plain[cls].mean(),
                wi_pruned[cls].mean(), wl_pruned[cls].mean());
  }

  // 5. Propagation soundness, on small boxes inside the static boxes.
  std::printf("\n");
  for (const Mode& mode : kModes) {
    long long kept = 0, sols = 0, points = 0;
    int tightened = 0, calls = 0;
    for (int b = 0; b < boxes; ++b) {
      const auto& [pnet, sbox] = pruned_nets[b % pruned_nets.size()];
      const bool use_pruned = b % 2 == 0;
      const nnbb::Net& tnet = use_pruned ? pnet : net;
      const int n = tnet.n_in;
      std::vector<i64> lo(n), hi(n);
      if (use_pruned) {
        const i64 width[4] = {30, 6, 4, 10};
        for (int i = 0; i < 4; ++i) {
          const i64 w = std::min(width[i], sbox.second[i] - sbox.first[i]);
          lo[i] = std::uniform_int_distribution<i64>(sbox.first[i], sbox.second[i] - w)(rng);
          hi[i] = lo[i] + std::uniform_int_distribution<i64>(0, w)(rng);
        }
      } else {
        const i64 width[5] = {30, 6, 4, 10, 0};
        for (int i = 0; i < 5; ++i) {
          lo[i] = std::uniform_int_distribution<i64>(kLo[i], kHi[i] - width[i])(rng);
          hi[i] = lo[i] + std::uniform_int_distribution<i64>(0, width[i])(rng);
        }
      }
      std::vector<i64> before(2 * (n + 1));
      for (int i = 0; i < n; ++i) {
        before[2 * (i + 1)] = lo[i];
        before[2 * (i + 1) + 1] = hi[i];
      }
      const Interval full = tnet.bounds_interval(lo.data(), hi.data());
      const i64 cut = std::uniform_int_distribution<i64>(full.lo, full.hi)(rng);
      const bool keep_low = rng() % 2 == 0;
      before[0] = keep_low ? full.lo - 5 : cut;
      before[1] = keep_low ? cut : full.hi + 5;
      std::vector<i64> after = before;
      nnbb::propagate(tnet, mode.method, mode.tighten, blackbox::Output(after.data(), after.size()));
      bool changed = after[0] > after[1];
      for (int i = 1; i <= n; ++i) changed = changed || after[2 * i] != before[2 * i] || after[2 * i + 1] != before[2 * i + 1];
      tightened += changed;
      ++calls;
      long long box = 1;
      for (int i = 0; i < n; ++i) box *= hi[i] - lo[i] + 1;
      points += box;
      const auto [k, s] = check_propagate(tnet, mode, before);
      kept += k;
      sols += s;
    }
    std::printf("propagate %-12s %4d of %d calls tightened an input or failed; boxes keep %5.1f%% of points"
                " (solutions %5.1f%%)\n",
                mode.name, tightened, calls, 100.0 * static_cast<double>(kept) / static_cast<double>(std::max(1LL, points)),
                100.0 * static_cast<double>(sols) / static_cast<double>(std::max(1LL, points)));
  }
  std::printf("propagate: every change follows from its explanation; no solution was lost\n");

  // 64-bit bounds (Huub, variables without declared domains): no overflow,
  // nothing changes.
  {
    const i64 big = std::numeric_limits<i64>::max() / 2;
    std::vector<i64> b(2 * (net.n_in + 1));
    for (std::size_t i = 0; i < b.size(); i += 2) {
      b[i] = -big;
      b[i + 1] = big;
    }
    const std::vector<i64> before = b;
    for (const auto method : {nnbb::Method::Interval, nnbb::Method::Linear}) {
      nnbb::propagate(net, method, nnbb::Tighten::Back, blackbox::Output(b.data(), b.size()));
      if (b != before) fail("64-bit bounds changed");
    }
    std::printf("64-bit bounds: left unchanged\n");
  }

  if (failures) {
    std::printf("%d failures\n", failures);
    return 1;
  }
  std::printf("all checks passed\n");
  return 0;
}
