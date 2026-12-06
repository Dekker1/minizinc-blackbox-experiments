% Value blackbox for OR-Tools CP-SAT (research prototype). Once every input is
% fixed, the outputs are fixed to the values returned by the library. The
% constraint must carry a blackbox_dll(library, args) annotation; blackbox_exec
% and float variables are not supported.
predicate fzn_blackbox(
    array[int] of var int: int_input,
    array[int] of var float: float_input,
    array[int] of var int: int_output,
    array[int] of var float: float_output,
) =
    assert(
        length(float_input) == 0 /\ length(float_output) == 0,
        "fzn_blackbox: OR-Tools supports integer variables only",
        ortools_blackbox(int_input, int_output),
    );

predicate ortools_blackbox(
    array[int] of var int: int_input,
    array[int] of var int: int_output,
);
