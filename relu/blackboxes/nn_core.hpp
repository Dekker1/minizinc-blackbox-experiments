// Integer ReLU network of any depth, with interval and linear-relaxation
// bounds. Generalises prototype 07 (two hidden layers) to L hidden layers and
// adds static per-neuron bounds with neuron elimination.
//
// The network:
//
//   z1 = W1 x + b1             h1 = floor(max(0, z1) / 2^s1)
//   zk = Wk h(k-1) + bk        hk = floor(max(0, zk) / 2^sk)      k = 2..L
//   v  = w . hL + b            y  = x[0] + floor(v / 2^s_out)
//
// with integer weights, so `forward` is exact.
//
// Static bounds. The text may carry bounds [zlo, zhi] for every
// pre-activation that hold on the whole box the model can ever pass (the
// model computes them offline, by enumeration, see instances/generate.py).
// `parse` then removes every neuron whose activation is constant on that box
// (dead neurons, zhi < 2^s, and saturated ones) and folds the constant into
// the next layer's bias. Interval arithmetic intersects every pre-activation
// with its static bound. This is the same preprocessing the MiniZinc
// decomposition gets (models/relu-neurons.mzn), so the comparison is fair.
//
// Two bound methods map an input box to an interval containing y for every
// integer point of the box:
//
// * `bounds_interval`: interval arithmetic, layer by layer (IBP). This is the
//   forward part of what a neuron-by-neuron decomposition propagates.
// * `bounds_linear`: back-substitution through a linear relaxation of every
//   activation (DeepPoly, Singh et al. 2019; CROWN, Zhang et al. 2018). The
//   pre-activation bounds of every layer after the first are themselves
//   computed by back-substitution to the inputs. The result is intersected
//   with the interval bounds, so it is never wider.
//
// Relaxation of one activation h = floor(max(0, z) / S), z in [l, u]:
//   upper  h <= z / S                         if l >= 0
//          h <= u (z - l) / ((u - l) S)       if l < 0 < u (chord of max(0, z))
//   lower  h >= (z - S + 1) / S  or  h >= 0, whichever is larger at the
//          wider end of [l, u] (the usual CROWN choice of slope 1 or 0)
// and h is the constant floor(max(0, l) / S) when l and u give the same value.
// The output uses x0 + v / S - (S - 1) / S <= y <= x0 + v / S.
//
// Arithmetic is in long double (64-bit double on arm64). Every real bound is
// widened by a margin before it is rounded inward to an integer, which
// absorbs rounding error; all true values are integers, so rounding inward is
// exact. The unit test checks soundness on random boxes.

#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "../../common/blackbox/bounds.hpp"

namespace nnbb {

using i64 = std::int64_t;
using real = long double;

struct Interval {
  i64 lo;
  i64 hi;
};

inline i64 floor_div_pow2(i64 v, int s) {
  // Floor division by 2^s, also for negative v.
  const i64 d = i64{1} << s;
  i64 q = v / d;
  if (v % d != 0 && v < 0) --q;
  return q;
}

// floor(max(0, z) / 2^s)
inline i64 act(i64 z, int s) { return z > 0 ? (z >> s) : 0; }

constexpr i64 kNoLo = std::numeric_limits<i64>::min() / 4;
constexpr i64 kNoHi = std::numeric_limits<i64>::max() / 4;

struct Layer {
  int n_out = 0, n_in = 0;
  int s = 0;
  std::vector<i64> w;  // n_out x n_in, row-major
  std::vector<i64> b;
  std::vector<i64> zlo, zhi;  // static pre-activation bounds
  i64 W(int j, int i) const { return w[static_cast<std::size_t>(j) * n_in + i]; }
};

struct Net {
  int n_in = 0;
  std::vector<Layer> layers;
  std::vector<i64> w_out;
  i64 b_out = 0;
  int s_out = 0;
  int removed = 0;  // neurons removed by parse (constant on the static box)

  // The variables of a bounds-mode call, by position: y, x[0], ..., x[n_in - 1].
  std::size_t output_var() const { return 0; }
  std::size_t input_var(int i) const { return static_cast<std::size_t>(i) + 1; }
  std::size_t variables() const { return static_cast<std::size_t>(n_in) + 1; }

  // The bounds of those variables in a blackbox::Input or blackbox::Output.
  template <class View> auto output(const View& v) const { return v[output_var()]; }
  template <class View> auto input(const View& v, int i) const { return v[input_var(i)]; }

  // Text format (one comma-separated list):
  //   n_in, L, H, s_1, ..., s_L, s_out,
  //   W1 (H x n_in), b1, then for k = 2..L: Wk (H x H), bk,
  //   w_out (H), b_out,
  //   has_bounds (0 or 1), then if 1: zlo (L x H), zhi (L x H)
  static Net parse(const std::string& text) {
    std::vector<i64> v;
    std::stringstream stream(text);
    std::string token;
    while (std::getline(stream, token, ',')) v.push_back(std::stoll(token));
    std::size_t p = 0;
    auto next = [&]() {
      if (p >= v.size()) throw std::invalid_argument("network: too short");
      return v[p++];
    };
    Net n;
    n.n_in = static_cast<int>(next());
    const int L = static_cast<int>(next());
    const int H = static_cast<int>(next());
    if (n.n_in < 1 || L < 1 || H < 1 || L > 16 || H > 4096) throw std::invalid_argument("network: bad sizes");
    std::vector<int> shifts(L);
    for (int k = 0; k < L; ++k) shifts[k] = static_cast<int>(next());
    n.s_out = static_cast<int>(next());
    for (int s : shifts) {
      if (s < 0 || s > 40) throw std::invalid_argument("network: bad shift");
    }
    if (n.s_out < 0 || n.s_out > 40) throw std::invalid_argument("network: bad shift");
    n.layers.resize(L);
    for (int k = 0; k < L; ++k) {
      Layer& layer = n.layers[k];
      layer.n_out = H;
      layer.n_in = k == 0 ? n.n_in : H;
      layer.s = shifts[k];
      layer.w.resize(static_cast<std::size_t>(layer.n_out) * layer.n_in);
      for (auto& x : layer.w) x = next();
      layer.b.resize(H);
      for (auto& x : layer.b) x = next();
      layer.zlo.assign(H, kNoLo);
      layer.zhi.assign(H, kNoHi);
    }
    n.w_out.resize(H);
    for (auto& x : n.w_out) x = next();
    n.b_out = next();
    const i64 has_bounds = next();
    if (has_bounds == 1) {
      for (auto& layer : n.layers)
        for (auto& x : layer.zlo) x = next();
      for (auto& layer : n.layers)
        for (auto& x : layer.zhi) x = next();
      for (auto& layer : n.layers)
        for (int j = 0; j < layer.n_out; ++j)
          if (layer.zlo[j] > layer.zhi[j]) throw std::invalid_argument("network: empty static bound");
    } else if (has_bounds != 0) {
      throw std::invalid_argument("network: bad bounds flag");
    }
    if (p != v.size()) throw std::invalid_argument("network: wrong number of values");
    n.eliminate();
    return n;
  }

  // Removes every neuron whose activation is constant on the static box and
  // folds the constant into the next layer's bias (or the output bias).
  void eliminate() {
    for (std::size_t k = 0; k < layers.size(); ++k) {
      Layer& layer = layers[k];
      std::vector<int> keep;
      std::vector<std::pair<int, i64>> constant;
      for (int j = 0; j < layer.n_out; ++j) {
        const i64 lo = act(layer.zlo[j], layer.s), hi = act(layer.zhi[j], layer.s);
        if (layer.zlo[j] != kNoLo && layer.zhi[j] != kNoHi && lo == hi) {
          constant.push_back({j, lo});
        } else {
          keep.push_back(j);
        }
      }
      if (constant.empty()) continue;
      removed += static_cast<int>(constant.size());
      // Fold constants into the consumer.
      if (k + 1 < layers.size()) {
        Layer& nextl = layers[k + 1];
        for (int r = 0; r < nextl.n_out; ++r) {
          for (auto [j, c] : constant) nextl.b[r] += nextl.W(r, j) * c;
        }
        std::vector<i64> w;
        for (int r = 0; r < nextl.n_out; ++r)
          for (int j : keep) w.push_back(nextl.W(r, j));
        nextl.w = std::move(w);
        nextl.n_in = static_cast<int>(keep.size());
      } else {
        for (auto [j, c] : constant) b_out += w_out[j] * c;
        std::vector<i64> w;
        for (int j : keep) w.push_back(w_out[j]);
        w_out = std::move(w);
      }
      // Shrink this layer.
      Layer shrunk;
      shrunk.n_out = static_cast<int>(keep.size());
      shrunk.n_in = layer.n_in;
      shrunk.s = layer.s;
      for (int j : keep) {
        for (int i = 0; i < layer.n_in; ++i) shrunk.w.push_back(layer.W(j, i));
        shrunk.b.push_back(layer.b[j]);
        shrunk.zlo.push_back(layer.zlo[j]);
        shrunk.zhi.push_back(layer.zhi[j]);
      }
      layer = std::move(shrunk);
    }
  }

  int live_neurons() const {
    int c = 0;
    for (const auto& l : layers) c += l.n_out;
    return c;
  }

  // Exact output for one integer input point.
  i64 forward(const i64* x) const {
    std::vector<i64> in(x, x + n_in), out;
    for (const auto& layer : layers) {
      out.assign(layer.n_out, 0);
      for (int j = 0; j < layer.n_out; ++j) {
        i64 z = layer.b[j];
        for (int i = 0; i < layer.n_in; ++i) z += layer.W(j, i) * in[i];
        out[j] = act(z, layer.s);
      }
      in.swap(out);
    }
    i64 v = b_out;
    for (std::size_t k = 0; k < w_out.size(); ++k) v += w_out[k] * in[k];
    return x[0] + floor_div_pow2(v, s_out);
  }

  // ---------------------------------------------------------------------
  // Interval arithmetic
  // ---------------------------------------------------------------------

  struct IntervalTrace {
    std::vector<std::vector<Interval>> z;  // per layer
    Interval y{0, 0};
    bool empty = false;
  };

  IntervalTrace interval_trace(const i64* lo, const i64* hi) const {
    IntervalTrace t;
    t.z.resize(layers.size());
    std::vector<i64> alo(lo, lo + n_in), ahi(hi, hi + n_in), nlo, nhi;
    for (std::size_t k = 0; k < layers.size(); ++k) {
      const Layer& layer = layers[k];
      t.z[k].resize(layer.n_out);
      nlo.assign(layer.n_out, 0);
      nhi.assign(layer.n_out, 0);
      for (int j = 0; j < layer.n_out; ++j) {
        i64 l = layer.b[j], u = layer.b[j];
        for (int i = 0; i < layer.n_in; ++i) {
          const i64 w = layer.W(j, i);
          l += w >= 0 ? w * alo[i] : w * ahi[i];
          u += w >= 0 ? w * ahi[i] : w * alo[i];
        }
        l = std::max(l, layer.zlo[j]);
        u = std::min(u, layer.zhi[j]);
        if (l > u) {
          t.empty = true;
          t.y = {1, 0};
          return t;
        }
        t.z[k][j] = {l, u};
        nlo[j] = act(l, layer.s);
        nhi[j] = act(u, layer.s);
      }
      alo.swap(nlo);
      ahi.swap(nhi);
    }
    i64 l = b_out, u = b_out;
    for (std::size_t k = 0; k < w_out.size(); ++k) {
      l += w_out[k] >= 0 ? w_out[k] * alo[k] : w_out[k] * ahi[k];
      u += w_out[k] >= 0 ? w_out[k] * ahi[k] : w_out[k] * alo[k];
    }
    t.y = {lo[0] + floor_div_pow2(l, s_out), hi[0] + floor_div_pow2(u, s_out)};
    return t;
  }

  Interval bounds_interval(const i64* lo, const i64* hi) const { return interval_trace(lo, hi).y; }

  // ---------------------------------------------------------------------
  // Linear relaxation with back-substitution
  // ---------------------------------------------------------------------

  // h >= al z + bl and h <= au z + bu for one activation.
  struct Relax {
    real al, bl, au, bu;
  };

  static Relax relax(i64 l, i64 u, int s) {
    const real S = std::ldexp(real{1}, s);
    const i64 hl = act(l, s), hu = act(u, s);
    if (hl == hu) return {0, static_cast<real>(hl), 0, static_cast<real>(hl)};
    Relax r{};
    if (l >= 0) {
      r.au = 1 / S;
      r.bu = 0;
    } else {
      const real slope = static_cast<real>(u) / (static_cast<real>(u) - static_cast<real>(l));
      r.au = slope / S;
      r.bu = -slope * static_cast<real>(l) / S;
    }
    if (l >= 0 || u >= -l) {
      r.al = 1 / S;
      r.bl = -(S - 1) / S;
    } else {
      r.al = 0;
      r.bl = static_cast<real>(hl);
    }
    return r;
  }

  static real margin(real x) { return 1e-7L * std::fabs(x) + 1e-5L; }

  // A linear function c . x + c0 of the inputs.
  struct LinearForm {
    std::vector<real> c;
    real c0 = 0;
  };

  real concretise(const LinearForm& f, const i64* lo, const i64* hi, bool upper) const {
    real acc = f.c0;
    for (int i = 0; i < n_in; ++i) {
      const bool take_hi = (f.c[i] >= 0) == upper;
      acc += f.c[i] * static_cast<real>(take_hi ? hi[i] : lo[i]);
    }
    return acc;
  }

  // Linear bound (upper or lower) of c . h_m + c0 + x0_coef * x0 in the
  // inputs, through the relaxations r[0..m], where h_m is the output of layer
  // m (0-based).
  LinearForm back(int m, std::vector<real> c, real c0, const std::vector<std::vector<Relax>>& r,
                  real x0_coef, bool upper) const {
    for (int k = m; k >= 0; --k) {
      const Layer& layer = layers[k];
      std::vector<real> d(layer.n_out, 0);
      for (int j = 0; j < layer.n_out; ++j) {
        if (c[j] == 0) continue;
        const bool use_upper = (c[j] >= 0) == upper;
        const Relax& rel = r[k][j];
        d[j] = c[j] * (use_upper ? rel.au : rel.al);
        c0 += c[j] * (use_upper ? rel.bu : rel.bl);
      }
      std::vector<real> nc(layer.n_in, 0);
      for (int j = 0; j < layer.n_out; ++j) {
        if (d[j] == 0) continue;
        c0 += d[j] * static_cast<real>(layer.b[j]);
        for (int i = 0; i < layer.n_in; ++i) nc[i] += d[j] * static_cast<real>(layer.W(j, i));
      }
      c.swap(nc);
    }
    LinearForm f;
    f.c = std::move(c);
    f.c[0] += x0_coef;
    f.c0 = c0;
    return f;
  }

  // With `forms`, also returns the linear lower and upper bounds of y in x
  // (valid on this box) as forms[0] <= y <= forms[1]. An empty interval
  // (lo > hi) means the box holds no point consistent with the static bounds.
  Interval bounds_linear(const i64* lo, const i64* hi, LinearForm* forms = nullptr) const {
    const IntervalTrace t = interval_trace(lo, hi);
    if (t.empty) return {1, 0};
    const int L = static_cast<int>(layers.size());
    std::vector<std::vector<Relax>> r(L);
    for (int k = 0; k < L; ++k) {
      const Layer& layer = layers[k];
      r[k].resize(layer.n_out);
      for (int j = 0; j < layer.n_out; ++j) {
        i64 l = t.z[k][j].lo, u = t.z[k][j].hi;
        // Layer-1 pre-activations are affine in x: interval bounds are exact.
        // Later ones: back-substitute z = W h(k-1) + b through r[0..k-1].
        if (k > 0 && act(l, layer.s) != act(u, layer.s)) {
          std::vector<real> c(layer.n_in);
          for (int i = 0; i < layer.n_in; ++i) c[i] = static_cast<real>(layer.W(j, i));
          const real b = static_cast<real>(layer.b[j]);
          const real rl = concretise(back(k - 1, c, b, r, 0, false), lo, hi, false);
          const real ru = concretise(back(k - 1, c, b, r, 0, true), lo, hi, true);
          l = std::max(l, static_cast<i64>(std::ceil(rl - margin(rl))));
          u = std::min(u, static_cast<i64>(std::floor(ru + margin(ru))));
          if (l > u) return {1, 0};
        }
        r[k][j] = relax(l, u, layer.s);
      }
    }
    const real S = std::ldexp(real{1}, s_out);
    real yb[2];
    for (int side = 0; side < 2; ++side) {
      const bool upper = side == 1;
      std::vector<real> c(w_out.size());
      for (std::size_t k = 0; k < w_out.size(); ++k) c[k] = static_cast<real>(w_out[k]) / S;
      const real c0 = static_cast<real>(b_out) / S + (upper ? 0 : -(S - 1) / S);
      const LinearForm f = back(L - 1, c, c0, r, 1, upper);
      yb[side] = concretise(f, lo, hi, upper);
      if (forms != nullptr) forms[side] = f;
    }
    Interval y{static_cast<i64>(std::ceil(yb[0] - margin(yb[0]))),
               static_cast<i64>(std::floor(yb[1] + margin(yb[1])))};
    y.lo = std::max(y.lo, t.y.lo);
    y.hi = std::min(y.hi, t.y.hi);
    return y;
  }
};

enum class Method { Interval, Linear };

// How input bounds are tightened against the output bounds.
//   None   output bounds only
//   Back   (Linear only) propagate L(x) <= ub(y) and U(x) >= lb(y) to the
//          inputs, where L(x) <= y <= U(x) are the linear forms of the output
//          bounds: one pass, no new relaxation
enum class Tighten { None, Back };

// Tightens x_i with f(x) = c . x + c0 <= rhs over the box: c_i x_i <= rhs -
// c0 - (smallest value of the other terms). Returns false if x_i is empty.
inline bool tighten_from_form(const Net::LinearForm& f, real rhs, int i, int n, std::vector<i64>& lo,
                              std::vector<i64>& hi) {
  const real c = f.c[i];
  if (std::fabs(c) < 1e-12L) return true;
  real rest = rhs - f.c0;
  real scale = std::fabs(rhs) + std::fabs(f.c0);
  for (int j = 0; j < n; ++j) {
    if (j == i) continue;
    const real term = f.c[j] * static_cast<real>(f.c[j] >= 0 ? lo[j] : hi[j]);
    rest -= term;
    scale += std::fabs(term);
  }
  const real bound = rest / c;
  const real eps = (1e-7L * scale + 1e-5L) / std::fabs(c);
  if (c > 0) {
    if (bound + eps < static_cast<real>(hi[i])) hi[i] = static_cast<i64>(std::floor(bound + eps));
  } else {
    if (bound - eps > static_cast<real>(lo[i])) lo[i] = static_cast<i64>(std::ceil(bound - eps));
  }
  return lo[i] <= hi[i];
}

// One bounds propagation over the variables [y, x[0..n_in)] of `out`, which
// starts as a copy of the call's input.
//
// Order matters for Chuffed. It explains each change eagerly, with the
// current bounds of the blueprint variables, while it applies the returned
// bounds in index order. A derivation may therefore only use the new bounds
// of variables at lower indices and the given bounds of the others. So y
// (index 0) is computed from the given input bounds, and the inputs are then
// tightened one at a time, using y's new bounds, the inputs already done, and
// the given bounds of the inputs still to come.
constexpr i64 kMaxInput = i64{1} << 30;

inline void propagate(const Net& net, Method m, Tighten tighten, const blackbox::Output& out) {
  const int n = net.n_in;
  std::vector<i64> lo(n), hi(n);
  for (int i = 0; i < n; ++i) {
    lo[i] = net.input(out, i).lb();
    hi[i] = net.input(out, i).ub();
    if (lo[i] > hi[i]) return;  // an empty domain: the solver fails anyway
    // Huub passes 64-bit bounds, and an input without a declared domain
    // could overflow the i64 products below. Such a box is far outside any
    // network's static box, so propagating nothing is both sound and cheap.
    if (lo[i] < -kMaxInput || hi[i] > kMaxInput) return;
  }
  Net::LinearForm forms[2];
  const Interval y = m == Method::Linear ? net.bounds_linear(lo.data(), hi.data(), forms)
                                         : net.bounds_interval(lo.data(), hi.data());
  if (y.lo > y.hi) {
    // No point of the box is consistent with the static bounds (cannot
    // happen when the model's domains lie inside the static box).
    net.output(out).set_lb(net.output(out).ub() + 1);
    return;
  }
  net.output(out).tighten_lb(y.lo);
  net.output(out).tighten_ub(y.hi);
  if (net.output(out).lb() > net.output(out).ub()) return;
  if (tighten == Tighten::None || m != Method::Linear) return;
  if (forms[0].c.size() != static_cast<std::size_t>(n)) return;
  const i64 ylo = net.output(out).lb(), yhi = net.output(out).ub();
  Net::LinearForm neg_upper = forms[1];  // -U(x) <= -lb(y)
  for (auto& c : neg_upper.c) c = -c;
  neg_upper.c0 = -neg_upper.c0;
  for (int i = 0; i < n; ++i) {
    if (lo[i] == hi[i]) continue;
    const bool ok = tighten_from_form(forms[0], static_cast<real>(yhi), i, n, lo, hi) &&
                    tighten_from_form(neg_upper, -static_cast<real>(ylo), i, n, lo, hi);
    net.input(out, i).set_lb(lo[i]);
    net.input(out, i).set_ub(hi[i]);
    if (!ok) return;  // no value left: report the empty domain
  }
}

}  // namespace nnbb
