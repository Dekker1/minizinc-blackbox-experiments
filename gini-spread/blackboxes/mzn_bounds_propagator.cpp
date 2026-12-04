// A bounds propagator written in MiniZinc, run through the MiniZinc evaluator
// (software/mzn-eval). The model is compiled into the library: CMake embeds
// <name>_lb.mzn as MZN_PROPAGATOR_MODEL, so there is no file to find at run time.
//
// The model's main(x, y) receives the current bounds of the propagator's
// variables, as (lb, ub) pairs, and returns the new bounds in the same layout.
#include <minizinc/minizinc_eval.hh>

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <exception>
#include <vector>

#include "mzn_propagator_model.h"  // defines MZN_PROPAGATOR_MODEL

namespace {
struct Instance {
  MiniZinc::MznEvaluator eval;
  Instance() { eval.loadModelString(MZN_PROPAGATOR_MODEL, MZN_PROPAGATOR_NAME); }
};

Instance* make_instance() {
  try {
    return new Instance();
  } catch (const std::exception& e) {
    std::fprintf(stderr, "%s: cannot load the propagator model: %s\n", MZN_PROPAGATOR_NAME,
                 e.what());
  } catch (...) {
    std::fprintf(stderr, "%s: cannot load the propagator model\n", MZN_PROPAGATOR_NAME);
  }
  std::abort();
}
}  // namespace

extern "C" {

void* fzn_init(const char** /*args*/, size_t /*args_size*/) { return make_instance(); }

// Every instance gets its own evaluator: MiniZinc's environment is not safe to
// share between threads.
void* fzn_clone(void* /*instance*/) { return make_instance(); }

void fzn_free(void* instance) { delete static_cast<Instance*>(instance); }

void fzn_blackbox(void* instance, const int64_t* int_in, size_t int_in_size,
                  const double* /*float_in*/, size_t /*float_in_size*/, int64_t* int_out,
                  size_t int_out_size, double* /*float_out*/, size_t /*float_out_size*/) {
  auto* inst = static_cast<Instance*>(instance);
  std::vector<long long> in(int_in, int_in + int_in_size);
  MiniZinc::MznEvaluator::params_t out;
  try {
    out = inst->eval.eval({in, {}});
  } catch (const std::exception& e) {
    std::fprintf(stderr, "%s: evaluation failed: %s\n", MZN_PROPAGATOR_NAME, e.what());
    std::abort();
  }
  if (out.first.size() != int_out_size) {
    std::fprintf(stderr, "%s: main returned %zu values, expected %zu\n", MZN_PROPAGATOR_NAME,
                 out.first.size(), int_out_size);
    std::abort();
  }
  for (size_t i = 0; i < int_out_size; ++i) {
    int_out[i] = out.first[i];
  }
}

}  // extern "C"
