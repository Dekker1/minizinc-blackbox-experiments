% Pure baseline from the minimizing partridge post: Chebyshev shell search
% without a position variable. Branch on the shell max(x, y), then x, then
% y, largest square first.
include "packing.mzn";

array[Square] of var int: shell = [max(x[i], y[i]) | i in Square];

% The model's search; search-*.mzn turns it into a solve item.
array[int] of ann: model_search = [int_search(
    [[shell[i], x[i], y[i]][k] | i in Square, k in 1 .. 3],
    input_order,
    indomain_min,
)];
