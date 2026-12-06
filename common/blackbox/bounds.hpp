// Views on the integer arrays of a bounds-mode blackbox call.
//
// In bounds mode, fzn_blackbox receives each integer variable of the
// constraint as a pair [lb, ub], in argument order, and writes the tightened
// pairs back in the same layout. These views name a variable by its position
// in that order: a propagator reads in[x].lb() rather than in[2 * x], and
// tightens out[x].set_ub(v) rather than out[2 * x + 1] = v.
//
// The views do not own the arrays and do not check indices. Each library
// still checks the sizes against its data once per call, before reading.

#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>

namespace blackbox {

// The bounds of one variable, read-only.
class Bounds {
 public:
  explicit Bounds(const std::int64_t* pair) : pair_(pair) {}

  std::int64_t lb() const { return pair_[0]; }
  std::int64_t ub() const { return pair_[1]; }
  bool assigned() const { return pair_[0] == pair_[1]; }
  // The value of an assigned variable.
  std::int64_t value() const { return pair_[0]; }

 private:
  const std::int64_t* pair_;
};

// The bounds of one variable in the output, which a propagator tightens.
// The setters store what they are given; tighten_lb and tighten_ub keep the
// tighter of the current and the given bound.
class MutableBounds {
 public:
  explicit MutableBounds(std::int64_t* pair) : pair_(pair) {}

  std::int64_t lb() const { return pair_[0]; }
  std::int64_t ub() const { return pair_[1]; }
  bool assigned() const { return pair_[0] == pair_[1]; }
  std::int64_t value() const { return pair_[0]; }

  // const, like the Output that hands out these views: they write through
  // the pointer, not into the view.
  void set_lb(std::int64_t v) const { pair_[0] = v; }
  void set_ub(std::int64_t v) const { pair_[1] = v; }
  void tighten_lb(std::int64_t v) const { pair_[0] = std::max(pair_[0], v); }
  void tighten_ub(std::int64_t v) const { pair_[1] = std::min(pair_[1], v); }

 private:
  std::int64_t* pair_;
};

// The variables of a call, as fzn_blackbox's int_in and int_in_size.
class Input {
 public:
  Input(const std::int64_t* data, std::size_t size) : data_(data), size_(size) {}

  Bounds operator[](std::size_t x) const { return Bounds(data_ + 2 * x); }
  // The number of variables, half the number of integers.
  std::size_t variables() const { return size_ / 2; }
  std::size_t size() const { return size_; }
  const std::int64_t* data() const { return data_; }

 private:
  const std::int64_t* data_;
  std::size_t size_;
};

// The tightened variables, as fzn_blackbox's int_out and int_out_size.
class Output {
 public:
  Output(std::int64_t* data, std::size_t size) : data_(data), size_(size) {}

  MutableBounds operator[](std::size_t x) const { return MutableBounds(data_ + 2 * x); }
  std::size_t variables() const { return size_ / 2; }
  std::size_t size() const { return size_; }
  std::int64_t* data() const { return data_; }

  // Starts the output as a copy of the input, as every propagator here does:
  // whatever it does not tighten stays as it came in.
  void copy_from(const Input& in) const {
    std::copy(in.data(), in.data() + std::min(in.size(), size_), data_);
  }

 private:
  std::int64_t* data_;
  std::size_t size_;
};

}  // namespace blackbox
