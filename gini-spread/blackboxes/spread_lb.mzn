% ν-centred assignment θν (Definition 2)
function float: theta(tuple(int, int): x, float: v) =
  if x.2 <= v then
    x.2
  elseif x.1 >= v then
    x.1
  else
    v
  endif;

% LBV'(X, v) = (1/n) * sum_i (theta(x_i, v) - v)^2
function float: lbv_prime(array[int] of tuple(int, int): X, float: v) =
  sum(i in index_set(X))(
    pow(theta(X[i], v) - v, 2)
  ) / length(X);


function int: spread_lb(array[int] of tuple(int, int): X, tuple(int, int): M, int: s) =
  let {
    int: m_l = M.1 + ((M.2 - M.1) div 2);
    int: m_r = m_l + 1;
    float: V_l = lbv_prime(X, m_l / length(X));
    float: V_r = lbv_prime(X, m_r / length(X));
  } in
  if V_l = 0 \/ V_r = 0 then
    0
  elseif V_l = V_r then
    floor(V_l * s)
  elseif V_l < V_r then
    if M.1 >= m_l then
      floor(V_l * s)
    else
      spread_lb(X, (M.1, m_l), s)
    endif
  elseif m_r >= M.2 then
    floor(V_r * s)
  else
    spread_lb(X, (m_r, M.2), s)
  endif;

% Entry point for mzn_bounds_propagator.cpp. `x` holds the current bounds of
% the propagator's variables, two entries (lb, ub) each, for X ++ [S, v] where
% S = sum(X). Returns the new bounds in the same layout: the lower bound of v
% rises, and once X is fixed both bounds of v are its value. The scale is fixed at 1; blackbox_impl.mzn asserts the model uses it.
function tuple(array[int] of int, array[int] of float): main(
  array[int] of int: x,
  array[int] of float: y
) = let {
  int: n = length(x) div 2;                         % |X| + 2
  array[int] of tuple(int, int): X = [(x[2*i - 1], x[2*i]) | i in 1..n - 2];
  tuple(int, int): M = (x[2*n - 3], x[2*n - 2]);
  bool: fixed = forall(i in index_set(X))(X[i].1 = X[i].2);
  int: k = n - 2;                                   % |X|
  int: t = sum(i in index_set(X))(X[i].1);
  % Once X is fixed, v is fixed to the value spread_val computes. A lower bound
  % alone leaves v free above it, and free search then finds "solutions" whose
  % v is far above the real Spread.
  int: lb = if fixed then sum(i in index_set(X))((k * X[i].1 - t) * (k * X[i].1 - t)) div (k * k * k)
            else spread_lb(X, M, 1) endif;
  int: ub = if fixed then lb else x[2*n] endif;
} in (x[1..2*n - 2] ++ [max(x[2*n - 1], lb), min(x[2*n], ub)], []);
