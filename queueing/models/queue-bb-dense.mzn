% Queueing control, blackbox bounds propagator with the default dense reason
% blueprint (ablation of queue-bb.mzn).
%
% Without a reason function, every output bound cites every bound of every
% variable (blackbox_default_reason). Sound but coarse for the learning
% solvers; for Gecode it only sets the subscriptions, which are the same.

include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "queue.mzn";

% The C++ library, by the absolute path that software/install.sh writes to
% blackbox_libs.mzn.
predicate queue_blackbox(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    queue_bb_lib,
    [],
);

% b, the scaled back-room staffing, carries the requirement as its domain.
predicate queue_policy(array[int] of var int: k, var int: wq) =
    let {
        var b_required .. b_max: b;
    } in
    queue_blackbox(k ++ [wq, b, capacity, arrival_rate, service_rate, scale]);
