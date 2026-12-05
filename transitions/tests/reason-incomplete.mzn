% A deliberately incomplete reason blueprint, for the control in
% crosscheck.py. It is reason-exact.mzn without lb(leave[i]) in the reason for
% lb(reach[j]): an explanation then claims that before alone forces the new
% lower bound on reach[j]. A solver that builds its explanations from the
% blueprint learns invalid clauses and can cut off the optimum. If a solver
% gave the right answers with this blueprint, it would not be using it.
function list of tuple(int, PropBnd): lower_bound_reason(1 .. 3: k) =
    if k = 3 then
        [(1, PR_LB)]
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

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): transition_reason() =
    [(k, lower_bound_reason(k), upper_bound_reason(k)) | k in 1 .. 3];
