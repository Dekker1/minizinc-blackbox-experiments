% Queueing control, policy value as a blackbox bounds propagator with the
% exact reason blueprint (queue-reason.mzn).
%
% blackboxes/queue_bb.cpp (built by software/install.sh queueing) bounds wq and b from the
% corners of the box of switching points and prunes the switching points
% against ub(wq) and lb(b): the paper's shaving, at every node. The instance
% data follow as fixed variables, so one declaration serves every instance.

include "blackbox_libs.mzn";
include "queue-reason.mzn";
include "queue.mzn";

% The C++ library, by the absolute path that software/install.sh writes to
% blackbox_libs.mzn.
predicate queue_blackbox(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    queue_bb_lib,
    [],
);

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): queue_blackbox_reason(
    list of var int: vs,
) = queue_reason(length(vs) - 6);

% b, the scaled back-room staffing, carries the requirement as its domain.
predicate queue_policy(array[int] of var int: k, var int: wq) =
    let {
        var b_required .. b_max: b;
    } in
    queue_blackbox(k ++ [wq, b, capacity, arrival_rate, service_rate, scale]);
