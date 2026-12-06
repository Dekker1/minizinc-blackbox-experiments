% Exact reason blueprint of the queueing blackbox (blackboxes/queue_bb.cpp).
%
% Variables (1-based): switching points 1 .. N, wq N + 1, b N + 2, then the
% four fixed parameters. Wq and B are non-decreasing in every switching
% point, so each new bound reads a fixed half of the input bounds:
%
%   lb(wq), lb(b) <- lb(k_j) for all j       ub(wq), ub(b) <- ub(k_j) for all j
%   lb(k_i) <- lb(wq), lb(b), ub(k_j) j != i  ub(k_i) <- ub(wq), ub(b), lb(k_j) j != i
%
% The blueprint also sets the solvers' subscriptions.

include "experimental/blackbox.mzn";

% Literals explaining a new lower bound of variable t, for n switching points.
function list of tuple(int, PropBnd): queue_lower_reason(int: n, int: t) =
    if t <= n then
        [(n + 1, PR_LB), (n + 2, PR_LB)] ++ [(j, PR_UB) | j in 1 .. n where j != t]
    elseif t <= n + 2 then
        [(j, PR_LB) | j in 1 .. n]
    else
        []
    endif;

% Literals explaining a new upper bound of variable t.
function list of tuple(int, PropBnd): queue_upper_reason(int: n, int: t) =
    if t <= n then
        [(n + 1, PR_UB), (n + 2, PR_UB)] ++ [(j, PR_LB) | j in 1 .. n where j != t]
    elseif t <= n + 2 then
        [(j, PR_UB) | j in 1 .. n]
    else
        []
    endif;

% One comprehension over the variables, built from helper functions: other
% ways of writing a list of tuples containing lists crash MiniZinc 2.11.0
% (libminizinc #1122).
function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): queue_reason(int: n) =
    [
        (t, queue_lower_reason(n, t), queue_upper_reason(n, t))
      | t in 1 .. n + 6
    ];
