// Packing propagators for MiniZinc's blackbox_dll interface (MiniZinc 2.11).
//
// fzn_init receives four arguments from the models:
//   1. the mode: "colmajor" or "chebyshev" (order propagators), "waste"
//      (2D wasted-space bound) or "strip" (1D wasted-space bound on both
//      axes);
//   2. the board width W;
//   3. the board height H;
//   4. the square sizes, comma-separated, in the model's square order.
//
// Order mode variables, one [lb, ub] pair each:
//   position[1..P], x[1..P], y[1..P], side
// Waste and strip mode variables:
//   x[1..P], y[1..P], side
//
// The rules are in packing_core.hpp. Size mismatches and parse failures
// leave the bounds unchanged, which is always sound. A failure is reported
// as an empty interval on the variable whose bound could not be met.

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "packing_core.hpp"

namespace {

using packing::i64;

enum class Mode { ColumnMajor, Chebyshev, Waste, Strip };

struct Data {
  Mode mode = Mode::ColumnMajor;
  int width = 0;
  int height = 0;
  std::vector<int> sizes;
  std::unique_ptr<packing::Order> order;  // null in waste and strip modes

  bool is_order() const { return mode == Mode::ColumnMajor || mode == Mode::Chebyshev; }
  std::size_t parts() const { return sizes.size(); }
  std::size_t variables() const { return (is_order() ? 3 : 2) * parts() + 1; }
};

std::vector<int> parse_list(const char* text) {
  std::vector<int> values;
  std::stringstream stream(text);
  std::string token;
  while (std::getline(stream, token, ',')) values.push_back(std::stoi(token));
  return values;
}

std::shared_ptr<const Data> parse_data(const char** args, std::size_t args_size) {
  if (args_size != 4) throw std::invalid_argument("packing_bb: expected four arguments");
  auto data = std::make_shared<Data>();
  const std::string mode = args[0];
  if (mode == "colmajor") data->mode = Mode::ColumnMajor;
  else if (mode == "chebyshev") data->mode = Mode::Chebyshev;
  else if (mode == "waste") data->mode = Mode::Waste;
  else if (mode == "strip") data->mode = Mode::Strip;
  else throw std::invalid_argument("packing_bb: unknown mode");
  data->width = std::stoi(args[1]);
  data->height = std::stoi(args[2]);
  data->sizes = parse_list(args[3]);
  if (data->width < 1 || data->width > 4096 || data->height < 1 || data->height > 4096 || data->sizes.empty()) {
    throw std::invalid_argument("packing_bb: bad board or sizes");
  }
  for (int s : data->sizes) {
    if (s < 1 || s > std::min(data->width, data->height)) throw std::invalid_argument("packing_bb: bad size");
  }
  if (data->mode == Mode::ColumnMajor) {
    data->order = std::make_unique<packing::Order>(packing::OrderKind::ColumnMajor, data->width, data->height);
  } else if (data->mode == Mode::Chebyshev) {
    data->order = std::make_unique<packing::Order>(packing::OrderKind::Chebyshev, data->width, data->height);
  }
  return data;
}

// Per-instance working memory. fzn_clone runs once per search thread, so
// an instance is never used by two threads at once; the scratch buffers
// carry no information between calls.
struct Instance {
  std::shared_ptr<const Data> data;
  packing::Occupancy occupancy;
  packing::WasteScratch scratch;
};

packing::Interval read(const std::int64_t* in, std::size_t k) { return {in[2 * k], in[2 * k + 1]}; }

void write(std::int64_t* out, std::size_t k, packing::Interval v) {
  out[2 * k] = v.lb;
  out[2 * k + 1] = v.ub;
}

void run(Instance& inst, const std::int64_t* in, std::int64_t* out) {
  const Data& g = *inst.data;
  const std::size_t n = g.parts();
  if (!g.is_order()) {
    packing::WasteState st;
    st.x.resize(n);
    st.y.resize(n);
    for (std::size_t i = 0; i < n; ++i) {
      st.x[i] = read(in, i);
      st.y[i] = read(in, n + i);
    }
    st.side = read(in, 2 * n);
    const auto kind = g.mode == Mode::Waste ? packing::WasteKind::Area2D : packing::WasteKind::Strip1D;
    packing::propagate_waste(kind, g.width, g.height, g.sizes, st, inst.scratch);
    write(out, 2 * n, st.side);
    return;
  }
  packing::OrderState st;
  st.position.resize(n);
  st.x.resize(n);
  st.y.resize(n);
  for (std::size_t i = 0; i < n; ++i) {
    st.position[i] = read(in, i);
    st.x[i] = read(in, n + i);
    st.y[i] = read(in, 2 * n + i);
  }
  st.side = read(in, 3 * n);
  packing::propagate_order(*g.order, g.sizes, st, inst.occupancy);
  for (std::size_t i = 0; i < n; ++i) {
    write(out, i, st.position[i]);
    write(out, n + i, st.x[i]);
    write(out, 2 * n + i, st.y[i]);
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
    auto* inst = new Instance;
    try {
      inst->data = parse_data(args, args_size);
    } catch (...) {
      delete inst;
      return nullptr;
    }
    return inst;
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void* FZN_BLACKBOX_CALL fzn_clone(void* instance) noexcept {
  if (instance == nullptr) return nullptr;
  try {
    auto* inst = new Instance;
    inst->data = static_cast<Instance*>(instance)->data;
    return inst;
  } catch (...) {
    return nullptr;
  }
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_free(void* instance) noexcept {
  delete static_cast<Instance*>(instance);
}

FZN_BLACKBOX_EXPORT void FZN_BLACKBOX_CALL fzn_blackbox(
    void* instance,
    const std::int64_t* int_in, std::size_t int_in_size,
    const double* /*float_in*/, std::size_t /*float_in_size*/,
    std::int64_t* int_out, std::size_t int_out_size,
    double* /*float_out*/, std::size_t /*float_out_size*/) noexcept {
  std::copy(int_in, int_in + std::min(int_in_size, int_out_size), int_out);
  if (instance == nullptr) return;
  auto& inst = *static_cast<Instance*>(instance);
  const std::size_t expected = 2 * inst.data->variables();
  if (int_in_size != expected || int_out_size != expected) return;
  try {
    run(inst, int_in, int_out);
  } catch (...) {
    std::copy(int_in, int_in + int_in_size, int_out);
  }
}

}  // extern "C"
