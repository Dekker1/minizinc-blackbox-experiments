// Value blackbox for Gini, in C++: called once all of X is fixed.
// Input: X ++ [scale]. Output: [floor(scale * Gini(X))], computed as in the
// decomposition (sum of |x_i - x_j| over pairs, times scale, over n * sum(X)).
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

extern "C" void fzn_blackbox(void* /*instance*/, const int64_t* int_in, size_t int_in_size,
                             const double* /*float_in*/, size_t /*float_in_size*/,
                             int64_t* int_out, size_t int_out_size, double* /*float_out*/,
                             size_t /*float_out_size*/) {
  if (int_in_size < 2 || int_out_size != 1) {
    std::fprintf(stderr, "gini_val: expected X ++ [scale] in and one value out\n");
    std::abort();
  }
  const int64_t scale = int_in[int_in_size - 1];
  const size_t n = int_in_size - 1;
  int64_t m = 0;
  for (size_t i = 0; i < n; ++i) {
    m += int_in[i];
  }
  if (m == 0) {
    int_out[0] = 0;
    return;
  }
  int64_t diff_sum = 0;
  for (size_t i = 0; i < n; ++i) {
    for (size_t j = i + 1; j < n; ++j) {
      diff_sum += std::llabs(int_in[i] - int_in[j]);
    }
  }
  int_out[0] = std::llabs((diff_sum * scale) / static_cast<int64_t>(n)) / std::llabs(m);
}
