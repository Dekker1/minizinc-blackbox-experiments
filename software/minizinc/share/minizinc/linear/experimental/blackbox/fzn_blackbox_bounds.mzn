% EXPERIMENTAL bounds blackbox for MIP solvers. The MIP solver interface posts
% it as a user propagator. The solver also calls it with every variable fixed
% to check candidate solutions, so it must return an empty interval for every
% fixed assignment that violates the constraint. flat_reason is MiniZinc's
% flattened blueprint: HiGHS explains each derived bound by the input bounds
% its entry names, and calls the blackbox only when one of those changes.
% Only HiGHS with user propagator support implements it, with blackbox_dll and
% integer variables only.
predicate fzn_blackbox_bounds(
    array[int] of var int: int_input,
    array[int] of var float: float_input,
    array[int] of int: flat_reason,
) = mip_blackbox_bounds(int_input, float_input, flat_reason);

predicate mip_blackbox_bounds(
    array[int] of var int: int_input,
    array[int] of var float: float_input,
    array[int] of int: flat_reason,
);
