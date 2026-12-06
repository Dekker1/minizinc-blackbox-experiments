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
// Order mode variables, one [lb, ub] pair each (the views of
// ../../common/blackbox/bounds.hpp index them):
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

#include "../../common/blackbox/bounds.hpp"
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

  // The variables of a call, by position (see the file comment). Only the
  // order modes have position variables.
  std::size_t position_var(std::size_t i) const { return i; }
  std::size_t x_var(std::size_t i) const { return (is_order() ? parts() : 0) + i; }
  std::size_t y_var(std::size_t i) const { return (is_order() ? 2 : 1) * parts() + i; }
  std::size_t side_var() const { return (is_order() ? 3 : 2) * parts(); }
  std::size_t variables() const { return side_var() + 1; }

  // The bounds of those variables in an Input or an Output.
  template <class View> auto position(const View& v, std::size_t i) const { return v[position_var(i)]; }
  template <class View> auto x(const View& v, std::size_t i) const { return v[x_var(i)]; }
  template <class View> auto y(const View& v, std::size_t i) const { return v[y_var(i)]; }
  template <class View> auto side(const View& v) const { return v[side_var()]; }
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

packing::Interval read(blackbox::Bounds b) { return {b.lb(), b.ub()}; }

void write(blackbox::MutableBounds b, packing::Interval v) {
  b.set_lb(v.lb);
  b.set_ub(v.ub);
}

void run(Instance& inst, const blackbox::Input& in, const blackbox::Output& out) {
  const Data& g = *inst.data;
  const std::size_t n = g.parts();
  if (!g.is_order()) {
    packing::WasteState st;
    st.x.resize(n);
    st.y.resize(n);
    for (std::size_t i = 0; i < n; ++i) {
      st.x[i] = read(g.x(in, i));
      st.y[i] = read(g.y(in, i));
    }
    st.side = read(g.side(in));
    const auto kind = g.mode == Mode::Waste ? packing::WasteKind::Area2D : packing::WasteKind::Strip1D;
    packing::propagate_waste(kind, g.width, g.height, g.sizes, st, inst.scratch);
    write(g.side(out), st.side);
    return;
  }
  packing::OrderState st;
  st.position.resize(n);
  st.x.resize(n);
  st.y.resize(n);
  for (std::size_t i = 0; i < n; ++i) {
    st.position[i] = read(g.position(in, i));
    st.x[i] = read(g.x(in, i));
    st.y[i] = read(g.y(in, i));
  }
  st.side = read(g.side(in));
  packing::propagate_order(*g.order, g.sizes, st, inst.occupancy);
  for (std::size_t i = 0; i < n; ++i) {
    write(g.position(out, i), st.position[i]);
    write(g.x(out, i), st.x[i]);
    write(g.y(out, i), st.y[i]);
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
  const blackbox::Input in(int_in, int_in_size);
  const blackbox::Output out(int_out, int_out_size);
  out.copy_from(in);
  if (instance == nullptr) return;
  auto& inst = *static_cast<Instance*>(instance);
  const std::size_t expected = 2 * inst.data->variables();
  if (in.size() != expected || out.size() != expected) return;
  try {
    run(inst, in, out);
  } catch (...) {
    out.copy_from(in);
  }
}

}  // extern "C"
