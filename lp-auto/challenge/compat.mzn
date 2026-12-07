% MiniZinc 1.x syntax that the 2008-2010 challenge models use and MiniZinc 2
% no longer accepts. inventory.py adds this file to a model only when its plain
% compilation fails with one of these errors, and then to every configuration.
%
% - `int_search` with strings for its selection, choice and exploration.
% - `is_output`, an annotation on output variables. MiniZinc 2 picks output
%   variables itself, so here it means nothing.
%
% Other 1.x differences are model-level and get no shim here: a two-argument
% global_cardinality (an overload would hide the library's), and models that
% define their own version of a library predicate (2009 p1f, circuit).

annotation is_output;

function ann: compat_select(string: s) =
    if s = "input_order" then
        input_order
    elseif s = "first_fail" then
        first_fail
    elseif s = "anti_first_fail" then
        anti_first_fail
    elseif s = "smallest" then
        smallest
    elseif s = "largest" then
        largest
    elseif s = "occurrence" then
        occurrence
    elseif s = "most_constrained" then
        most_constrained
    elseif s = "max_regret" then
        max_regret
    elseif s = "dom_w_deg" then
        dom_w_deg
    else
        assert(false, "compat.mzn: unknown variable selection \"" ++ s ++ "\"", input_order)
    endif;

function ann: compat_choice(string: s) =
    if s = "indomain_min" then
        indomain_min
    elseif s = "indomain_max" then
        indomain_max
    elseif s = "indomain_middle" then
        indomain_middle
    elseif s = "indomain_median" then
        indomain_median
    elseif s = "indomain" then
        indomain
    elseif s = "indomain_random" then
        indomain_random
    elseif s = "indomain_split" then
        indomain_split
    elseif s = "indomain_reverse_split" then
        indomain_reverse_split
    elseif s = "indomain_interval" then
        indomain_interval
    else
        assert(false, "compat.mzn: unknown value choice \"" ++ s ++ "\"", indomain_min)
    endif;

function ann: int_search(
    array[int] of var int: x,
    string: select,
    string: choice,
    string: explore,
) =
    if explore = "complete" then
        int_search(x, compat_select(select), compat_choice(choice))
    else
        assert(false, "compat.mzn: unknown exploration \"" ++ explore ++ "\"", int_search(x, input_order, indomain_min))
    endif;
