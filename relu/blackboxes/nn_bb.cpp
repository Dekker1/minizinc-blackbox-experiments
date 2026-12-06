// ReLU network (any depth) as a MiniZinc blackbox_dll propagator.
//
// fzn_init receives two arguments (models/relu-blackbox.mzn, relu-value.mzn):
//   1. the method: "interval", "linear", "linear-back", or "value"
//   2. the network as one comma-separated list (nn_core.hpp, Net::parse),
//      one per control step: the ambient temperature is folded into the
//      layer-1 bias and the static neuron bounds are those of that step
//
// Bounds mode (minizinc_bounds_propagator): one [lb, ub] pair per variable,
//   y, x[0], ..., x[n_in - 1]
// where y = net(x). The views of ../../common/blackbox/bounds.hpp index the
// pairs, and Net::output and Net::input name the variables. The output
// bounds come from interval arithmetic or the linear relaxation;
// "linear-back" also tightens the inputs from the linear forms of the output
// bounds (nnbb::propagate).
//
// Value mode (minizinc_value_propagator, method "value"): int_in holds the
// n_in fixed inputs and int_out the single output, set to net(x) exactly.
//
// A failed parse or a size mismatch returns the bounds unchanged (or, in
// value mode, leaves the output at 0, which only happens with a broken model).
//
// At unload the library prints the number of calls per method to stderr
// ("nn_bb calls: ..."), which the harness keeps in the run's stderr.

#include "nn_core.hpp"

#include <atomic>
#include <cstdio>
#include <map>
#include <memory>
#include <mutex>
#include <string>

namespace {

struct Data {
  nnbb::Net net;
  nnbb::Method method = nnbb::Method::Linear;
  nnbb::Tighten tighten = nnbb::Tighten::None;
  bool value = false;
  int method_id = 0;
};

const char* kMethods[] = {"interval", "linear", "linear-back", "value"};
std::atomic<long long> calls[4];
std::atomic<long long> instances{0};
std::atomic<long long> removed_neurons{0};
std::atomic<long long> live_neurons{0};

struct Reporter {
  ~Reporter() {
    long long total = 0;
    for (auto& c : calls) total += c.load();
    if (total == 0 && instances.load() == 0) return;
    std::fprintf(stderr, "nn_bb calls:");
    for (int k = 0; k < 4; ++k) std::fprintf(stderr, " %s=%lld", kMethods[k], calls[k].load());
    std::fprintf(stderr, " networks=%lld live_neurons=%lld removed_neurons=%lld\n", instances.load(),
                 live_neurons.load(), removed_neurons.load());
  }
} reporter;

std::shared_ptr<const Data> parse_data(const char** args, std::size_t args_size) {
  if (args_size != 2) throw std::invalid_argument("nn_bb: expected two arguments");
  auto data = std::make_shared<Data>();
  const std::string method = args[0];
  if (method == "interval") {
    data->method = nnbb::Method::Interval;
    data->method_id = 0;
  } else if (method == "linear") {
    data->method = nnbb::Method::Linear;
    data->method_id = 1;
  } else if (method == "linear-back") {
    data->method = nnbb::Method::Linear;
    data->tighten = nnbb::Tighten::Back;
    data->method_id = 2;
  } else if (method == "value") {
    data->value = true;
    data->method_id = 3;
  } else {
    throw std::invalid_argument("nn_bb: unknown method");
  }
  data->net = nnbb::Net::parse(args[1]);
  ++instances;
  live_neurons += data->net.live_neurons();
  removed_neurons += data->net.removed;
  return data;
}

// Constraints with the same arguments share the parsed network while any of
// them is alive.
std::shared_ptr<const Data> make_data(const char** args, std::size_t args_size) {
  static std::mutex mutex;
  static std::map<std::string, std::weak_ptr<const Data>> cache;
  std::string key;
  for (std::size_t k = 0; k < args_size; ++k) key.append(args[k]).push_back('\n');
  std::lock_guard<std::mutex> lock(mutex);
  if (auto cached = cache[key].lock()) return cached;
  auto data = parse_data(args, args_size);
  cache[key] = data;
  return data;
}

struct Instance {
  std::shared_ptr<const Data> data;
};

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
    return new Instance{make_data(args, args_size)};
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

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(void* instance, const std::int64_t* int_in,
                                                        std::size_t int_in_size, const double* /*float_in*/,
                                                        std::size_t /*float_in_size*/, std::int64_t* int_out,
                                                        std::size_t int_out_size, double* /*float_out*/,
                                                        std::size_t /*float_out_size*/) noexcept {
  if (instance == nullptr) {
    if (int_in_size == int_out_size) std::copy(int_in, int_in + int_in_size, int_out);
    return;
  }
  const Data& data = *static_cast<Instance*>(instance)->data;
  const auto n = static_cast<std::size_t>(data.net.n_in);
  calls[data.method_id].fetch_add(1, std::memory_order_relaxed);
  try {
    if (data.value) {
      if (int_in_size == n && int_out_size == 1) int_out[0] = data.net.forward(int_in);
      return;
    }
    const blackbox::Input in(int_in, int_in_size);
    const blackbox::Output out(int_out, int_out_size);
    out.copy_from(in);
    if (in.size() != 2 * data.net.variables() || out.size() != in.size()) return;
    nnbb::propagate(data.net, data.method, data.tighten, out);
  } catch (...) {
    if (!data.value && int_in_size == int_out_size) std::copy(int_in, int_in + int_in_size, int_out);
  }
}

}  // extern "C"
