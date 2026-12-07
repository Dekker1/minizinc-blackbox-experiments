// MiniZinc blackbox_dll entry points for the general LP-relaxation
// propagator in lp_relax_core.hpp. See README.md for the arguments and that
// file for the presolve and the safety argument. Modelled on
// lp-relaxation/blackboxes/lp_bb.cpp.
//
// With LP_RELAX_STATS set in the environment, the library writes one line of
// call statistics to stderr when it unloads (summed over all instances):
//   lp_relax calls=... lp_solves=... iterations=... failures=... farkas=...
//            tightened=... fixings=... skips=... adapt_skips=... lp_s=... call_s=...
// With LP_RELAX_VERBOSE set, fzn_init writes one line describing the LP
// after presolve.
#include "lp_relax_core.hpp"

#include <cstdio>
#include <mutex>
#include <set>

#include "../../common/blackbox/bounds.hpp"

namespace {

std::mutex registry_mutex;
std::set<lprelax::Solver*>* live = nullptr;
lprelax::Stats freed;

void accumulate(lprelax::Stats& a, const lprelax::Stats& b) {
  a.calls += b.calls;
  a.lp_solves += b.lp_solves;
  a.iterations += b.iterations;
  a.failures += b.failures;
  a.farkas_failures += b.farkas_failures;
  a.bound_tightened += b.bound_tightened;
  a.fixings += b.fixings;
  a.unsafe_skips += b.unsafe_skips;
  a.repairs += b.repairs;
  a.skips_farkas += b.skips_farkas;
  a.skips_infinite += b.skips_infinite;
  a.skips_other += b.skips_other;
  a.adapt_skips += b.adapt_skips;
  a.lp_seconds += b.lp_seconds;
  a.call_seconds += b.call_seconds;
}

struct Report {
  ~Report() {
    if (std::getenv("LP_RELAX_STATS") == nullptr) return;
    std::lock_guard<std::mutex> lock(registry_mutex);
    lprelax::Stats s = freed;
    if (live != nullptr)
      for (auto* p : *live) accumulate(s, p->stats);
    std::fprintf(stderr,
                 "lp_relax calls=%lld lp_solves=%lld iterations=%lld failures=%lld farkas=%lld "
                 "tightened=%lld fixings=%lld skips=%lld adapt_skips=%lld lp_s=%.4f call_s=%.4f\n",
                 s.calls, s.lp_solves, s.iterations, s.failures, s.farkas_failures,
                 s.bound_tightened, s.fixings, s.unsafe_skips, s.adapt_skips, s.lp_seconds,
                 s.call_seconds);
  }
} report;

lprelax::Solver* make(std::shared_ptr<const lprelax::Data> data) {
  auto* s = new lprelax::Solver(std::move(data));
  std::lock_guard<std::mutex> lock(registry_mutex);
  if (live == nullptr) live = new std::set<lprelax::Solver*>();
  live->insert(s);
  return s;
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

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_init(const char** args, std::size_t nargs) noexcept {
  try {
    auto data = lprelax::parse_data(args, nargs);
    if (std::getenv("LP_RELAX_VERBOSE") != nullptr)
      std::fprintf(stderr, "%s\n", lprelax::describe(*data).c_str());
    return make(std::move(data));
  } catch (const std::exception& e) {
    std::fprintf(stderr, "lp_relax: %s\n", e.what());
    return nullptr;
  } catch (...) {
    std::fprintf(stderr, "lp_relax: unknown error in fzn_init\n");
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    return make(static_cast<lprelax::Solver*>(instance)->data);
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  auto* s = static_cast<lprelax::Solver*>(instance);
  if (s == nullptr) return;
  {
    std::lock_guard<std::mutex> lock(registry_mutex);
    accumulate(freed, s->stats);
    if (live != nullptr) live->erase(s);
  }
  delete s;
}

// Without valid instance data or matching sizes the bounds are returned
// unchanged, which is always sound.
FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(
    void* instance, const std::int64_t* int_in, std::size_t int_in_size,
    const double* /*float_in*/, std::size_t /*float_in_size*/, std::int64_t* int_out,
    std::size_t int_out_size, double* /*float_out*/, std::size_t /*float_out_size*/) noexcept {
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  auto* s = static_cast<lprelax::Solver*>(instance);
  if (s == nullptr) return;
  const std::size_t size = 2 * s->data->variables();
  if (in.size() != size || out.size() != size) return;
  try {
    lprelax::propagate(*s, in, out);
  } catch (...) {
    out.copy_from(in);
  }
}

}  // extern "C"
