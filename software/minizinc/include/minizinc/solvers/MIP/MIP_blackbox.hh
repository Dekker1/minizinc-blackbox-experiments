/* -*- mode: C++; c-basic-offset: 2; indent-tabs-mode: nil -*- */

/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/// EXPERIMENTAL: blackbox constraints for MIP solvers that accept a user propagator
/// (MIPWrapper::addUserPropagator). Only `blackbox_dll` libraries with integer variables are
/// supported. A bounds blackbox (fzn_blackbox_bounds) runs with the current bounds whenever a
/// bound named in its reason blueprint changes, and its blueprint becomes the reasons of the
/// bounds it derives. A value blackbox (fzn_blackbox) runs once all of its inputs are fixed,
/// and fixes its outputs, with all input bounds as the reason. MIPSolverinstance drops the
/// reasons that MZN_MIP_BLACKBOX_REASONS says not to use (by default those of value blackboxes).
///
/// The solver also calls the propagator with all columns fixed to check each candidate
/// solution, so a bounds blackbox must reject (return an empty interval for) every fixed
/// assignment that violates its constraint, as Gecode and Chuffed already require.

#pragma once

#include <minizinc/exception.hh>
#include <minizinc/plugin.hh>
#include <minizinc/solvers/MIP/MIP_wrap.hh>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace MiniZinc {

/// A loaded blackbox library, shared by every constraint that names it.
class MIPBlackboxLibrary {
public:
  using InitFn = void* (*)(const char**, size_t);
  using CloneFn = void* (*)(void*);
  using FreeFn = void (*)(void*);
  using BlackboxFn = void (*)(void*, const int64_t*, size_t, const double*, size_t, int64_t*,
                              size_t, double*, size_t);

  explicit MIPBlackboxLibrary(const std::string& path) : _plugin(path) {
    *reinterpret_cast<void**>(&blackbox) = _plugin.symbol("fzn_blackbox");
    *reinterpret_cast<void**>(&init) = optionalSymbol("fzn_init");
    *reinterpret_cast<void**>(&free) = optionalSymbol("fzn_free");
  }

  InitFn init = nullptr;
  FreeFn free = nullptr;
  BlackboxFn blackbox = nullptr;

private:
  Plugin _plugin;
  void* optionalSymbol(const char* name) {
    try {
      return _plugin.symbol(name);
    } catch (PluginError&) {
      return nullptr;
    }
  }
};

/// One blackbox constraint as a MIP user propagator over its integer columns.
class MIPBlackbox : public MIPUserPropagator {
public:
  /// Value mode: the first nInputs columns are inputs, the rest outputs. Bounds mode: nInputs
  /// is ignored and every column is passed as a lower/upper bound pair, and flatReason is
  /// MiniZinc's flattened reason blueprint (see setBlueprint).
  MIPBlackbox(std::shared_ptr<MIPBlackboxLibrary> library, const std::vector<std::string>& args,
              bool valueMode, size_t nColumns, size_t nInputs,
              const std::vector<long long>& flatReason = {})
      : _library(std::move(library)),
        _valueMode(valueMode),
        _nColumns(nColumns),
        _nInputs(valueMode ? nInputs : nColumns) {
    if (_valueMode) {
      // Every output bound depends on every input bound; inputs are never changed.
      reasonStart.assign(2 * _nColumns + 1, 0);
      for (size_t r = 0; r < 2 * _nColumns; ++r) {
        reasonStart[r + 1] = reasonStart[r] + (r >= 2 * _nInputs ? 2 * _nInputs : 0);
      }
      for (size_t r = 2 * _nInputs; r < 2 * _nColumns; ++r) {
        for (size_t q = 0; q < 2 * _nInputs; ++q) {
          reasonIndex.push_back(static_cast<int>(q));
        }
      }
    } else {
      setBlueprint(flatReason);
    }
    if (_library->init != nullptr) {
      std::vector<const char*> argv;
      argv.reserve(args.size());
      for (const auto& a : args) {
        argv.push_back(a.c_str());
      }
      _instance = _library->init(argv.data(), argv.size());
    }
    if (_valueMode) {
      _in.resize(_nInputs);
      _out.resize(_nColumns - _nInputs);
    } else {
      _in.resize(2 * _nColumns);
      _out.resize(2 * _nColumns);
    }
  }
  ~MIPBlackbox() override {
    if (_library->free != nullptr && _instance != nullptr) {
      _library->free(_instance);
    }
  }
  MIPBlackbox(const MIPBlackbox&) = delete;
  MIPBlackbox& operator=(const MIPBlackbox&) = delete;

  bool propagate(const double* lb, const double* ub, double* nlb, double* nub) override {
    ++calls;
    return _valueMode ? propagateValue(lb, ub, nlb, nub) : propagateBounds(lb, ub, nlb, nub);
  }

  long long calls = 0;

private:
  /// flatReason holds, for each column, [index, |R_lb|, (column, bound)..., |R_ub|, (column,
  /// bound)...] with 1-based indices, and bound 1 for the lower and 2 for the upper bound.
  /// Empty: every bound depends on every bound.
  void setBlueprint(const std::vector<long long>& flat) {
    const size_t nRef = 2 * _nColumns;
    std::vector<std::vector<int>> reasons(nRef);
    if (flat.empty()) {
      for (auto& r : reasons) {
        for (size_t q = 0; q < nRef; ++q) {
          r.push_back(static_cast<int>(q));
        }
      }
    } else {
      size_t pos = 0;
      auto next = [&]() {
        if (pos >= flat.size()) {
          throw Error("mip_blackbox_bounds: truncated reason blueprint");
        }
        return flat[pos++];
      };
      for (size_t k = 0; k < _nColumns; ++k) {
        const long long idx = next() - 1;
        if (idx < 0 || idx >= static_cast<long long>(_nColumns)) {
          throw Error("mip_blackbox_bounds: bad index in the reason blueprint");
        }
        for (int side = 0; side < 2; ++side) {
          const long long count = next();
          for (long long t = 0; t < count; ++t) {
            const long long var = next() - 1;
            const long long bnd = next() - 1;
            if (var < 0 || var >= static_cast<long long>(_nColumns) || (bnd != 0 && bnd != 1)) {
              throw Error("mip_blackbox_bounds: bad bound in the reason blueprint");
            }
            reasons[2 * idx + side].push_back(static_cast<int>(2 * var + bnd));
          }
        }
      }
      if (pos != flat.size()) {
        throw Error("mip_blackbox_bounds: trailing data in the reason blueprint");
      }
    }
    reasonStart.assign(1, 0);
    for (const auto& r : reasons) {
      reasonIndex.insert(reasonIndex.end(), r.begin(), r.end());
      reasonStart.push_back(static_cast<int>(reasonIndex.size()));
    }
  }

  /// Bounds beyond 32 bits are clipped, as in Chuffed: blackboxes are written for 32-bit values.
  static constexpr int64_t kMax = 2147483646;
  static int64_t lower(double v) {
    return v <= -kMax ? -kMax : std::min<int64_t>(kMax, static_cast<int64_t>(std::ceil(v - 1e-6)));
  }
  static int64_t upper(double v) {
    return v >= kMax ? kMax : std::max<int64_t>(-kMax, static_cast<int64_t>(std::floor(v + 1e-6)));
  }

  void call() {
    _library->blackbox(_instance, _in.data(), _in.size(), nullptr, 0, _out.data(), _out.size(),
                       nullptr, 0);
  }

  bool propagateBounds(const double* lb, const double* ub, double* nlb, double* nub) {
    for (size_t i = 0; i < _nColumns; ++i) {
      _in[2 * i] = lower(lb[i]);
      _in[2 * i + 1] = upper(ub[i]);
    }
    _out = _in;
    call();
    for (size_t i = 0; i < _nColumns; ++i) {
      const int64_t l = std::max(_in[2 * i], _out[2 * i]);
      const int64_t u = std::min(_in[2 * i + 1], _out[2 * i + 1]);
      if (l > u) {
        // An empty domain, which the solver explains from this column's reasons.
        nlb[i] = static_cast<double>(l);
        nub[i] = static_cast<double>(u);
        return true;
      }
      // Only tighten: a clipped bound must not replace an infinite one.
      if (l > _in[2 * i]) {
        nlb[i] = static_cast<double>(l);
      }
      if (u < _in[2 * i + 1]) {
        nub[i] = static_cast<double>(u);
      }
    }
    return true;
  }

  bool propagateValue(const double* lb, const double* ub, double* nlb, double* nub) {
    for (size_t i = 0; i < _nInputs; ++i) {
      const int64_t l = lower(lb[i]);
      if (l != upper(ub[i])) {
        return true;  // not all inputs fixed yet
      }
      _in[i] = l;
    }
    std::fill(_out.begin(), _out.end(), 0);
    call();
    // An output outside its bounds leaves it an empty domain, which the solver detects.
    for (size_t k = 0; k < _out.size(); ++k) {
      const size_t i = _nInputs + k;
      const auto v = static_cast<double>(_out[k]);
      nlb[i] = v;
      nub[i] = v;
    }
    return true;
  }

  std::shared_ptr<MIPBlackboxLibrary> _library;
  void* _instance = nullptr;
  bool _valueMode;
  size_t _nColumns;
  size_t _nInputs;
  std::vector<int64_t> _in;
  std::vector<int64_t> _out;
};

}  // namespace MiniZinc
