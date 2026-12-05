% p-dispersion, extensional (tuple-set) formulation.
%
% One auxiliary distance variable per pair of positions, linked to the two
% selected sites by a ternary table that lists every (site, site, distance)
% triple. This is the `tuple` baseline of the ModRef 2026 paper and the M_tb
% model of Iosif et al. (CP 2026).
%
% All pairs share one table of n_sites * (n_sites - 1) rows. The pair
% requirement is a lower bound on the pair's distance variable instead of a
% filter on the table rows: generalised arc consistency on the table then
% removes exactly the rows a filtered table would omit, and the model holds
% the table once instead of once per pair (building per-pair tables took 47 s
% to compile at n_sites = 200).

include "pdispersion.mzn";

% Every (a, b, distance[a, b]) triple for distinct sites a and b.
array[int, 1 .. 3] of int: site_pair_distance = array2d(
    1 .. n_sites * (n_sites - 1),
    1 .. 3,
    [[a, b, distance[a, b]][c] | a, b in Site where a != b, c in 1 .. 3],
);

% The distance between the sites selected for each pair of positions.
array[Pair] of var min_requirement .. max_distance: pair_distance;

% Each pair of positions is at least its required distance apart.
constraint :: "Pair requirement"
forall (k in Pair) (
    pair_distance[k] >= requirement[pair_first[k], pair_second[k]]
);

% Each pair takes a site pair and its distance from the shared table.
constraint :: "Pair distance from the table"
forall (k in Pair) (
    table([site[pair_first[k]], site[pair_second[k]], pair_distance[k]], site_pair_distance)
);

% The objective is the smallest pair distance.
constraint :: "Minimum of the pair distances"
min_distance = min(pair_distance);
