% Bounds blackbox for OR-Tools CP-SAT (research prototype). The constraint
% must carry a blackbox_dll(library, args) annotation; blackbox_exec and float
% variables are not supported. flat_reason is MiniZinc's flattened blueprint
% (one entry per variable, 1-based indices). Each tightened bound is explained
% eagerly by the snapshot of the input bounds named in its blueprint entry.
predicate fzn_blackbox_bounds(
    array[int] of var int: int_input,
    array[int] of var float: float_input,
    array[int] of int: flat_reason,
) =
    assert(
        length(float_input) == 0,
        "fzn_blackbox_bounds: OR-Tools supports integer variables only",
        ortools_blackbox_bounds(int_input, flat_reason),
    );

predicate ortools_blackbox_bounds(
    array[int] of var int: int_input,
    array[int] of int: flat_reason,
);
