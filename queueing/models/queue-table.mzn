% Queueing control, policy value as a table built at flattening time.
%
% Enumerates every policy (C(S, N) of them), evaluates it with
% policy_value (queue-eval.mzn) and keeps the rows (k_0, ..., k_{N-1}, wq)
% of the policies that meet the back-room requirement. The table gives
% domain consistency on the switching points and the objective, the
% strongest propagation possible, but its size grows combinatorially in S
% and N.

include "queue.mzn";

% All strictly increasing sequences of n values from lo .. hi, flattened.
function array[int] of int: increasing(int: n, int: lo, int: hi) =
    if n = 1 then
        [v | v in lo .. hi]
    else
        [x | v in lo .. hi - n + 1, x in with_prefix(v, increasing(n - 1, v + 1, hi), n - 1)]
    endif;

% Puts v in front of each length-m chunk of rest.
function array[int] of int: with_prefix(int: v, array[int] of int: rest, int: m) =
    [
        if j = 0 then
            v
        else
            rest[c * m + j]
        endif
      | c in 0 .. length(rest) div m - 1,
        j in 0 .. m
    ];

% Table row of a policy, or nothing if it misses the back-room requirement.
function array[int] of int: policy_row(array[int] of int: k) =
    let {
        tuple(int, int): v = value_of(k);
    } in
    if v.2 >= b_required then
        k ++ [v.1]
    else
        []
    endif;

array[int] of int: policies = increasing(workers, 0, capacity - 1);
int: n_policies = length(policies) div workers;
array[int] of int: rows = [
    x
  | p in 0 .. n_policies - 1,
    x in policy_row([policies[p * workers + i + 1] | i in Point])
];
array[int, int] of int: policy_table = array2d(
    1 .. length(rows) div (workers + 1),
    1 .. workers + 1,
    rows,
);

predicate queue_policy(array[int] of var int: k, var int: wq) = table(k ++ [wq], policy_table);
