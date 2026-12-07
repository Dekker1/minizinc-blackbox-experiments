% EXPERIMENTAL value blackbox for MIP solvers. The MIP solver interface posts
% it as a user propagator that fixes the outputs once all inputs are fixed.
% Only HiGHS with user propagator support implements it, with blackbox_dll and
% integer variables only.
predicate fzn_blackbox(
    array[int] of var int: int_input,
    array[int] of var float: float_input,
    array[int] of var int: int_output,
    array[int] of var float: float_output,
) = mip_blackbox(int_input, float_input, int_output, float_output);

predicate mip_blackbox(
    array[int] of var int: int_input,
    array[int] of var float: float_input,
    array[int] of var int: int_output,
    array[int] of var float: float_output,
);
