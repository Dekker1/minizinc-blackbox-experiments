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

// Research prototype: MiniZinc blackbox propagators (experimental/blackbox.mzn)
// as a CP-SAT constraint (BlackboxConstraintProto). The library is a shared
// object exporting fzn_blackbox and optionally fzn_init/fzn_clone/fzn_free.
// A process-wide registry calls fzn_init once per (library, args); every
// propagator (one per sat::Model, hence per worker / LNS fragment / probing
// model) owns its own fzn_clone.

#ifndef ORTOOLS_SAT_BLACKBOX_H_
#define ORTOOLS_SAT_BLACKBOX_H_

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "absl/synchronization/mutex.h"
#include "absl/types/span.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/model.h"

namespace operations_research {
namespace sat {

class BlackboxLibrary {
 public:
  // Returns the shared library for (path, args), loading it and calling
  // fzn_init on first use. On failure returns nullptr and sets *error.
  static std::shared_ptr<BlackboxLibrary> Get(
      const std::string& path, const std::vector<std::string>& args,
      std::string* error);
  ~BlackboxLibrary();

  // A fresh instance (fzn_clone of the root, or nullptr if stateless).
  void* NewInstance() const;
  void FreeInstance(void* instance) const;

  // Calls fzn_blackbox on the integer channel only.
  void Call(void* instance, const std::vector<int64_t>& in,
            std::vector<int64_t>& out) const;

  // Same, on a dedicated instance guarded by a mutex (solution checker, which
  // may run on any thread).
  void CallSerialized(const std::vector<int64_t>& in,
                      std::vector<int64_t>& out) const;

 private:
  BlackboxLibrary() = default;
  void* handle_ = nullptr;
  void* root_ = nullptr;
  void* (*init_)(const char**, size_t) = nullptr;
  void* (*clone_)(void*) = nullptr;
  void (*free_)(void*) = nullptr;
  void (*blackbox_)(void*, const int64_t*, size_t, const double*, size_t,
                    int64_t*, size_t, double*, size_t) = nullptr;
  mutable absl::Mutex checker_mutex_;
  mutable void* checker_instance_ = nullptr;
  mutable bool checker_instance_created_ = false;
};

// Returns an error message, or the empty string if the constraint is valid
// (shape, indices, and the library can be loaded).
std::string ValidateBlackboxConstraint(const CpModelProto& model,
                                       const ConstraintProto& ct);

// Point check: values[k] is the value of exprs[k]. For BOUNDS, the library is
// called on the box lb = ub = value and every value must lie inside the
// returned bounds (Gecode/Chuffed semantics: the propagator does not fail at
// the point). For VALUE, the outputs must equal the computed values.
bool BlackboxConstraintIsFeasible(const ConstraintProto& ct,
                                  absl::Span<const int64_t> values);

// Creates the propagator in the given model.
void LoadBlackboxConstraint(const ConstraintProto& ct, Model* m);

}  // namespace sat
}  // namespace operations_research

#endif  // ORTOOLS_SAT_BLACKBOX_H_
