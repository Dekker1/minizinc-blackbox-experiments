// Copyright 2010-2025 Google LLC
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

#include "ortools/sat/blackbox.h"

#if defined(_WIN32)
#error "blackbox constraints: dlopen-based loading is not implemented on Windows"
#endif
#include <dlfcn.h>

#include <algorithm>
#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "absl/base/no_destructor.h"
#include "absl/strings/str_cat.h"
#include "absl/synchronization/mutex.h"
#include "absl/types/span.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_mapping.h"
#include "ortools/sat/integer.h"
#include "ortools/sat/integer_base.h"
#include "ortools/sat/model.h"

namespace operations_research {
namespace sat {

namespace {

// Bounds handed to and accepted from a library are clamped to this range so
// that affine arithmetic on IntegerValue cannot overflow.
constexpr int64_t kBlackboxMax = int64_t{1} << 60;

int64_t Clamp(int64_t v) { return std::clamp(v, -kBlackboxMax, kBlackboxMax); }

// MiniZinc passes the library name without extension (for example
// ".../lib/tdtrans"); try the same candidates as Gecode.
std::vector<std::string> Candidates(const std::string& name) {
  std::vector<std::string> c = {name};
  const size_t slash = name.find_last_of('/');
  const std::string dir =
      slash == std::string::npos ? "" : name.substr(0, slash + 1);
  const std::string base =
      slash == std::string::npos ? name : name.substr(slash + 1);
  for (const char* ext : {".dylib", ".so"}) {
    c.push_back(name + ext);
    if (base.rfind("lib", 0) != 0) c.push_back(dir + "lib" + base + ext);
  }
  return c;
}

struct Registry {
  absl::Mutex mutex;
  std::map<std::pair<std::string, std::vector<std::string>>,
           std::shared_ptr<BlackboxLibrary>>
      libraries;
};

Registry& GetRegistry() {
  static absl::NoDestructor<Registry> registry;
  return *registry;
}

}  // namespace

std::shared_ptr<BlackboxLibrary> BlackboxLibrary::Get(
    const std::string& path, const std::vector<std::string>& args,
    std::string* error) {
  Registry& registry = GetRegistry();
  absl::MutexLock lock(&registry.mutex);
  auto& slot = registry.libraries[{path, args}];
  if (slot != nullptr) return slot;

  std::shared_ptr<BlackboxLibrary> lib(new BlackboxLibrary());
  std::string dl_errors;
  for (const std::string& candidate : Candidates(path)) {
    lib->handle_ = dlopen(candidate.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (lib->handle_ != nullptr) break;
    const char* e = dlerror();
    if (e != nullptr) absl::StrAppend(&dl_errors, "\n  ", e);
  }
  if (lib->handle_ == nullptr) {
    *error = absl::StrCat("cannot load blackbox library '", path, "'",
                          dl_errors);
    registry.libraries.erase({path, args});
    return nullptr;
  }
  *reinterpret_cast<void**>(&lib->blackbox_) =
      dlsym(lib->handle_, "fzn_blackbox");
  *reinterpret_cast<void**>(&lib->init_) = dlsym(lib->handle_, "fzn_init");
  *reinterpret_cast<void**>(&lib->clone_) = dlsym(lib->handle_, "fzn_clone");
  *reinterpret_cast<void**>(&lib->free_) = dlsym(lib->handle_, "fzn_free");
  if (lib->blackbox_ == nullptr) {
    *error = absl::StrCat("blackbox library '", path,
                          "' does not export fzn_blackbox");
    registry.libraries.erase({path, args});
    return nullptr;
  }
  if (lib->init_ != nullptr) {
    if (lib->clone_ == nullptr) {
      *error = absl::StrCat("blackbox library '", path,
                            "' exports fzn_init but not fzn_clone");
      registry.libraries.erase({path, args});
      return nullptr;
    }
    std::vector<const char*> argv;
    argv.reserve(args.size());
    for (const std::string& a : args) argv.push_back(a.c_str());
    lib->root_ = lib->init_(argv.data(), argv.size());
  }
  slot = lib;
  return lib;
}

BlackboxLibrary::~BlackboxLibrary() {
  // The registry never releases libraries, so this only runs at exit, if at
  // all. The handle is not dlclose()d.
  if (free_ != nullptr) {
    if (checker_instance_ != nullptr) free_(checker_instance_);
    if (root_ != nullptr) free_(root_);
  }
}

void* BlackboxLibrary::NewInstance() const {
  return root_ == nullptr ? nullptr : clone_(root_);
}

void BlackboxLibrary::FreeInstance(void* instance) const {
  if (instance != nullptr && free_ != nullptr) free_(instance);
}

void BlackboxLibrary::Call(void* instance, const std::vector<int64_t>& in,
                           std::vector<int64_t>& out) const {
  blackbox_(instance, in.data(), in.size(), nullptr, 0, out.data(), out.size(),
            nullptr, 0);
}

void BlackboxLibrary::CallSerialized(const std::vector<int64_t>& in,
                                     std::vector<int64_t>& out) const {
  absl::MutexLock lock(&checker_mutex_);
  if (!checker_instance_created_) {
    checker_instance_ = NewInstance();
    checker_instance_created_ = true;
  }
  Call(checker_instance_, in, out);
}

namespace {

std::vector<std::string> Args(const BlackboxConstraintProto& bb) {
  return std::vector<std::string>(bb.args().begin(), bb.args().end());
}

// For output bound 2*k+side, the list of input bound references.
std::vector<std::vector<int>> BlueprintOf(const BlackboxConstraintProto& bb) {
  const int n = bb.exprs_size();
  std::vector<std::vector<int>> reasons(2 * n);
  if (bb.reasons().empty()) {
    std::vector<int> all(2 * n);
    for (int r = 0; r < 2 * n; ++r) all[r] = r;
    for (auto& r : reasons) r = all;
    return reasons;
  }
  for (int k = 0; k < n; ++k) {
    const auto& br = bb.reasons(k);
    reasons[2 * k].assign(br.lower_bound_reason().begin(),
                          br.lower_bound_reason().end());
    reasons[2 * k + 1].assign(br.upper_bound_reason().begin(),
                              br.upper_bound_reason().end());
  }
  return reasons;
}

class BlackboxBoundsPropagator : public PropagatorInterface {
 public:
  BlackboxBoundsPropagator(std::vector<AffineExpression> exprs,
                           std::vector<std::vector<int>> blueprint,
                           std::shared_ptr<BlackboxLibrary> lib, Model* model)
      : exprs_(std::move(exprs)),
        blueprint_(std::move(blueprint)),
        lib_(std::move(lib)),
        instance_(lib_->NewInstance()),
        integer_trail_(model->GetOrCreate<IntegerTrail>()),
        in_(2 * exprs_.size()),
        out_(2 * exprs_.size()) {}

  ~BlackboxBoundsPropagator() override { lib_->FreeInstance(instance_); }

  bool Propagate() final {
    const int n = static_cast<int>(exprs_.size());
    for (int k = 0; k < n; ++k) {
      in_[2 * k] = Clamp(integer_trail_->LowerBound(exprs_[k]).value());
      in_[2 * k + 1] = Clamp(integer_trail_->UpperBound(exprs_[k]).value());
    }
    out_ = in_;
    lib_->Call(instance_, in_, out_);
    for (int k = 0; k < n; ++k) {
      const int64_t lb = Clamp(out_[2 * k]);
      if (lb > in_[2 * k]) {
        BuildReason(2 * k);
        if (!integer_trail_->SafeEnqueue(
                exprs_[k].GreaterOrEqual(IntegerValue(lb)), reason_)) {
          return false;
        }
      }
      const int64_t ub = Clamp(out_[2 * k + 1]);
      if (ub < in_[2 * k + 1]) {
        BuildReason(2 * k + 1);
        if (!integer_trail_->SafeEnqueue(
                exprs_[k].LowerOrEqual(IntegerValue(ub)), reason_)) {
          return false;
        }
      }
    }
    return true;
  }

  void RegisterWith(GenericLiteralWatcher* watcher) {
    const int id = watcher->Register(this);
    const int n = static_cast<int>(exprs_.size());
    std::vector<bool> watched(2 * n, false);
    for (const auto& r : blueprint_) {
      for (const int ref : r) watched[ref] = true;
    }
    for (int k = 0; k < n; ++k) {
      if (exprs_[k].IsConstant()) continue;
      if (watched[2 * k]) watcher->WatchLowerBound(exprs_[k], id);
      if (watched[2 * k + 1]) watcher->WatchUpperBound(exprs_[k], id);
    }
    watcher->SetPropagatorPriority(id, 3);
    watcher->NotifyThatPropagatorMayNotReachFixedPointInOnePass(id);
  }

 private:
  // Reason from the input snapshot (not the current bounds, which earlier
  // pushes of the same call may have tightened).
  void BuildReason(int output_ref) {
    reason_.clear();
    for (const int ref : blueprint_[output_ref]) {
      const int j = ref / 2;
      const IntegerValue v(in_[ref]);
      reason_.push_back(ref % 2 == 0 ? exprs_[j].GreaterOrEqual(v)
                                     : exprs_[j].LowerOrEqual(v));
    }
  }

  const std::vector<AffineExpression> exprs_;
  const std::vector<std::vector<int>> blueprint_;
  const std::shared_ptr<BlackboxLibrary> lib_;
  void* instance_;
  IntegerTrail* integer_trail_;
  std::vector<int64_t> in_, out_;
  std::vector<IntegerLiteral> reason_;
};

class BlackboxValuePropagator : public PropagatorInterface {
 public:
  BlackboxValuePropagator(std::vector<AffineExpression> exprs, int num_inputs,
                          std::shared_ptr<BlackboxLibrary> lib, Model* model)
      : exprs_(std::move(exprs)),
        num_inputs_(num_inputs),
        lib_(std::move(lib)),
        instance_(lib_->NewInstance()),
        integer_trail_(model->GetOrCreate<IntegerTrail>()),
        in_(num_inputs),
        out_(exprs_.size() - num_inputs) {}

  ~BlackboxValuePropagator() override { lib_->FreeInstance(instance_); }

  bool Propagate() final {
    reason_.clear();
    for (int k = 0; k < num_inputs_; ++k) {
      if (!integer_trail_->IsFixed(exprs_[k])) return true;
      const IntegerValue v = integer_trail_->FixedValue(exprs_[k]);
      in_[k] = v.value();
      reason_.push_back(exprs_[k].GreaterOrEqual(v));
      reason_.push_back(exprs_[k].LowerOrEqual(v));
    }
    std::fill(out_.begin(), out_.end(), 0);
    lib_->Call(instance_, in_, out_);
    for (int k = num_inputs_; k < static_cast<int>(exprs_.size()); ++k) {
      const IntegerValue v(Clamp(out_[k - num_inputs_]));
      if (!integer_trail_->SafeEnqueue(exprs_[k].GreaterOrEqual(v), reason_)) {
        return false;
      }
      if (!integer_trail_->SafeEnqueue(exprs_[k].LowerOrEqual(v), reason_)) {
        return false;
      }
    }
    return true;
  }

  void RegisterWith(GenericLiteralWatcher* watcher) {
    const int id = watcher->Register(this);
    for (int k = 0; k < num_inputs_; ++k) {
      if (!exprs_[k].IsConstant()) watcher->WatchAffineExpression(exprs_[k], id);
    }
    watcher->SetPropagatorPriority(id, 3);
  }

 private:
  const std::vector<AffineExpression> exprs_;
  const int num_inputs_;
  const std::shared_ptr<BlackboxLibrary> lib_;
  void* instance_;
  IntegerTrail* integer_trail_;
  std::vector<int64_t> in_, out_;
  std::vector<IntegerLiteral> reason_;
};

}  // namespace

std::string ValidateBlackboxConstraint(const CpModelProto& model,
                                       const ConstraintProto& ct) {
  const BlackboxConstraintProto& bb = ct.blackbox();
  if (!ct.enforcement_literal().empty()) {
    return "blackbox constraints do not support enforcement literals";
  }
  const int n = bb.exprs_size();
  for (const LinearExpressionProto& expr : bb.exprs()) {
    if (expr.vars_size() > 1) {
      return "blackbox constraint expressions must be affine";
    }
  }
  if (bb.mode() == BlackboxConstraintProto::VALUE) {
    if (bb.num_inputs() < 0 || bb.num_inputs() > n) {
      return "blackbox constraint: num_inputs out of range";
    }
  } else {
    if (!bb.reasons().empty() && bb.reasons_size() != n) {
      return "blackbox constraint: need one reason entry per expression";
    }
    for (const auto& r : bb.reasons()) {
      for (const int ref : r.lower_bound_reason()) {
        if (ref < 0 || ref >= 2 * n) return "blackbox reason out of range";
      }
      for (const int ref : r.upper_bound_reason()) {
        if (ref < 0 || ref >= 2 * n) return "blackbox reason out of range";
      }
    }
  }
  std::string error;
  if (BlackboxLibrary::Get(bb.library(), Args(bb), &error) == nullptr) {
    return error;
  }
  return "";
}

bool BlackboxConstraintIsFeasible(const ConstraintProto& ct,
                                  absl::Span<const int64_t> values) {
  const BlackboxConstraintProto& bb = ct.blackbox();
  std::string error;
  const std::shared_ptr<BlackboxLibrary> lib =
      BlackboxLibrary::Get(bb.library(), Args(bb), &error);
  if (lib == nullptr) return false;
  const int n = static_cast<int>(values.size());
  if (bb.mode() == BlackboxConstraintProto::VALUE) {
    const int num_inputs = bb.num_inputs();
    std::vector<int64_t> in(values.begin(), values.begin() + num_inputs);
    std::vector<int64_t> out(n - num_inputs, 0);
    lib->CallSerialized(in, out);
    for (int k = num_inputs; k < n; ++k) {
      if (out[k - num_inputs] != values[k]) return false;
    }
    return true;
  }
  std::vector<int64_t> in(2 * n);
  for (int k = 0; k < n; ++k) in[2 * k] = in[2 * k + 1] = Clamp(values[k]);
  std::vector<int64_t> out = in;
  lib->CallSerialized(in, out);
  for (int k = 0; k < n; ++k) {
    if (Clamp(out[2 * k]) > in[2 * k] || Clamp(out[2 * k + 1]) < in[2 * k]) {
      return false;
    }
  }
  return true;
}

void LoadBlackboxConstraint(const ConstraintProto& ct, Model* m) {
  const BlackboxConstraintProto& bb = ct.blackbox();
  auto* mapping = m->GetOrCreate<CpModelMapping>();
  std::vector<AffineExpression> exprs = mapping->Affines(bb.exprs());
  std::string error;
  std::shared_ptr<BlackboxLibrary> lib =
      BlackboxLibrary::Get(bb.library(), Args(bb), &error);
  CHECK(lib != nullptr) << error;  // Checked by model validation.
  auto* watcher = m->GetOrCreate<GenericLiteralWatcher>();
  if (bb.mode() == BlackboxConstraintProto::VALUE) {
    auto* p = new BlackboxValuePropagator(std::move(exprs), bb.num_inputs(),
                                          std::move(lib), m);
    p->RegisterWith(watcher);
    m->TakeOwnership(p);
  } else {
    auto* p = new BlackboxBoundsPropagator(std::move(exprs), BlueprintOf(bb),
                                           std::move(lib), m);
    p->RegisterWith(watcher);
    m->TakeOwnership(p);
  }
}

}  // namespace sat
}  // namespace operations_research
