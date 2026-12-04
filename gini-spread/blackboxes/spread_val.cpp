// Value blackbox for Spread (variance), in C++: called once all of X is fixed.
// Input: X ++ [scale]. Output: [scale * sum((n x_i - sum X)^2) div n^3], the
// same integer quantity as spread_decomp in the jobshop model.
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

extern "C" void fzn_blackbox(void* /*instance*/, const int64_t* int_in, size_t int_in_size,
                             const double* /*float_in*/, size_t /*float_in_size*/,
                             int64_t* int_out, size_t int_out_size, double* /*float_out*/,
                             size_t /*float_out_size*/) {
  if (int_in_size < 2 || int_out_size != 1) {
    std::fprintf(stderr, "spread_val: expected X ++ [scale] in and one value out\n");
    std::abort();
  }
  const int64_t scale = int_in[int_in_size - 1];
  const int64_t n = static_cast<int64_t>(int_in_size - 1);
  int64_t sum = 0;
  for (int64_t i = 0; i < n; ++i) {
    sum += int_in[i];
  }
  int64_t s = 0;
  for (int64_t i = 0; i < n; ++i) {
    const int64_t term = n * int_in[i] - sum;
    s += term * term;
  }
  int_out[0] = (s * scale) / (n * n * n);
}
