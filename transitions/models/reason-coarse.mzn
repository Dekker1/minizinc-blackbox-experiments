% Coarse reason blueprint (ablation): every output bound is explained by all
% six input bounds.
function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): transition_reason() =
    blackbox_default_reason(3);
