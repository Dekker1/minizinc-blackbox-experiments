% The control of crosscheck.py: the interval propagator with a blueprint
% that leaves out every input bound but the temperature's. Explanations built
% from it are too general, so an LCG solver that uses them learns nogoods
% that cut real solutions and can prove a wrong optimum.

include "../models/relu-blackbox.mzn";

function string: bb_method() = "interval";

function list of tuple(int, PropBnd): theta_bounds_only(int: k) =
    if k = output_index then
        [(2, bound) | bound in PropBnd]
    else
        []
    endif;

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): network_reason() =
    [(k, theta_bounds_only(k), theta_bounds_only(k)) | k in 1 .. 5];
