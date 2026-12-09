% ν-centred assignment θν (Definition 2)
function float: theta(tuple(int, int): x, float: v) =
 if x.2 <= v then
   x.2
 elseif x.1 >= v then
   x.1
 else
   v
 endif;

% Gini(X, ν) for the ν-centred assignment, using Eq. (2) on the sorted θν-values
function float: gini_inner(array[int] of tuple(int, int): X, float: v) =
 let {
   any: t = [theta(x, v) | x in X];
   any: denom = length(X) * sum(t);
 } in
 if denom = 0 then
   0
 else
   sum(i in index_set(X), j in i..max(index_set(X)))(
     abs(t[i] - t[j])
   ) / denom
 endif;

% Move l left while Gini(X, βl) = Gr, stopping either at L or when it differs.
% Returns (l', Gl').
function tuple(int, float): gini_move_left(
   array[int] of tuple(int,int): X,
   array[int] of float: B,
   int: L,
   int: l,
   float: Gr
) =
 let { float: Gl = gini_inner(X, B[l]) } in
 if (Gl = Gr) /\ (l > L) then
   gini_move_left(X, B, L, l - 1, Gr)
 else
   (l, Gl)
 endif;

% Binary chop from Algorithm 2, but returning the index m (= R at termination)
function int: gini_argmin_index(
   array[int] of tuple(int,int): X,
   array[int] of float: B,
   int: L,
   int: R
) =
 if L >= R then
   R
 else
   let {
     int: l0 = L + floor((R - L) / 2);
     int: r0 = l0 + 1;
     float: Gl0 = gini_inner(X, B[l0]);
     float: Gr0 = gini_inner(X, B[r0])
   } in if Gl0 = Gr0 then
     if l0 > L then
       let {
         tuple(int, float): t = gini_move_left(X, B, L, l0 - 1, Gr0);
         int: l = t.1;
         float: Gl = t.2
       } in
         if Gl = Gr0 /\ l = L then
           % matches: else { L <- r; break } then continue with (L=r, R)
           gini_argmin_index(X, B, r0, R)
         elseif Gl < Gr0 then
           gini_argmin_index(X, B, L, l)
         else
           gini_argmin_index(X, B, r0, R)
         endif
     else
       % l == L: set L <- r and continue
       gini_argmin_index(X, B, r0, R)
     endif
   elseif Gl0 < Gr0 then
     gini_argmin_index(X, B, L, l0)
   else
     gini_argmin_index(X, B, r0, R)
   endif
 endif;

function int: gini_lb(array[int] of tuple(int,int): X, int: s) =
 let {
   int: n = length(X);
   array[1..2*n] of float: B =
     sort(
       [ X[i].1 | i in 1..n ] ++
       [ X[i].2 | i in 1..n ]
     );
   int: m = gini_argmin_index(X, B, 1, 2*n);
   float: G = gini_inner(X, B[m])
 } in
 floor(G * s);

% Entry point for mzn_bounds_propagator.cpp. `x` holds the current bounds of
% the propagator's variables, two entries (lb, ub) each, for X ++ [v]. Returns
% the new bounds in the same layout: the lower bound of v rises, and once X is
% fixed both bounds of v are its value.
% The scale is fixed at 10000; blackbox_impl.mzn asserts the model uses it.
function tuple(array[int] of int, array[int] of float): main(
  array[int] of int: x,
  array[int] of float: y
) = let {
  int: n = length(x) div 2;                         % |X| + 1
  array[int] of tuple(int, int): X = [(x[2*i - 1], x[2*i]) | i in 1..n - 1];
  bool: fixed = forall(i in index_set(X))(X[i].1 = X[i].2);
  int: k = n - 1;                                   % |X|
  int: t = sum(i in index_set(X))(X[i].1);
  int: d = sum(i in index_set(X), j in i + 1..k)(abs(X[i].1 - X[j].1));
  % Once X is fixed, v is fixed to the value gini_val computes. A lower bound
  % alone leaves v free above it, and free search then finds "solutions" whose
  % v is far above the real Gini.
  int: lb = if not fixed then gini_lb(X, 10000) elseif t = 0 then 0
            else ((d * 10000) div k) div t endif;
  int: ub = if fixed then lb else x[2*n] endif;
} in (x[1..2*n - 2] ++ [max(x[2*n - 1], lb), min(x[2*n], ub)], []);
