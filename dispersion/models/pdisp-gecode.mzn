% p-dispersion with Gecode's built-in minimum-distance constraint.
%
% gecode_minimum_distance posts the ModRef 2026 propagators: forward pruning
% from assigned positions, pairwise upper bounds on min_distance, and the
% greedy conflict-matching upper bound. By default they live in one
% advisor-based propagator. Gecode only (6.6.0 and later).

include "gecode.mzn";
include "pdispersion.mzn";

% min_distance is the smallest distance between selected sites, and every
% pair of positions meets its requirement.
constraint :: "Minimum distance (Gecode)"
gecode_minimum_distance(site, distance, min_distance, requirement);
