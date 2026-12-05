% Exact reason blueprint for the transition blackboxes.
%
% Variables: 1 = before, 2 = leave[i], 3 = reach[j]. Each new bound is a
% monotone function of exactly two input bounds:
%   ub(before)   <- lb(leave[i]), ub(reach[j])
%   ub(leave[i]) <- lb(before), ub(reach[j])
%   lb(reach[j]) <- lb(before), lb(leave[i])
% The other three bounds never change.
function list of tuple(int, PropBnd): lower_bound_reason(1 .. 3: k) =
    if k = 3 then
        [(1, PR_LB), (2, PR_LB)]
    else
        []
    endif;

function list of tuple(int, PropBnd): upper_bound_reason(1 .. 3: k) =
    if k = 1 then
        [(2, PR_LB), (3, PR_UB)]
    elseif k = 2 then
        [(1, PR_LB), (3, PR_UB)]
    else
        []
    endif;

% A function, not a parameter: in MiniZinc 2.11.0 a parameter of this type
% takes the index set of each inner list from the first element. Tuple
% literals containing lists crash the compiler (libminizinc #1122), hence the
% comprehension.
function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): transition_reason() =
    [(k, lower_bound_reason(k), upper_bound_reason(k)) | k in 1 .. 3];
