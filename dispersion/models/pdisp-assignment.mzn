% Assignment view of site, shared by the blackbox formulations.
%
% A bounds propagator only sees [lb, ub] for each variable, so it cannot see
% which sites have been removed from the middle of a site domain. Each
% position therefore also gets one boolean per site, channelled to site.

include "pdispersion.mzn";

% assigned[i, a] holds exactly when position i selects site a.
array[Position, Site] of var bool: assigned;

% The booleans expose the full site domains to a bounds propagator, and
% their pruning flows back into site.
constraint :: "Assignment booleans mirror site"
forall (i in Position, a in Site) (
    assigned[i, a] <-> site[i] = a
);
