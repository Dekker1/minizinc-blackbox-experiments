% p-dispersion with one blackbox minimum-distance propagator per pair of
% positions.
%
% Adapted from projects/p-dispersion-blackbox/models/
% pdisp-blackbox-pairwise{,-cpp}.mzn. The propagation rule is forward
% checking, applied to a single pair (i, j). Splitting the constraint makes
% the reason blueprint exact: a site removed from j is explained by site[i]
% and lb(min_distance) alone, instead of by the sites of every other
% position. A lazy clause generation solver can then learn short nogoods.
%
% The distance matrix reaches the library by reference. The companion data
% file <instance>.bb.dzn names a binary copy of the matrix by its absolute
% path (instances/generate.py writes both), and the model passes it with a
% checksum computed here from the distance array itself. The library aborts
% if the file does not match, so the blackbox always propagates the same data
% the other formulations see. Passing the matrix as text puts one copy into
% every pair's annotation, n^2 p^2 / 2 numbers in all.
include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "pdisp-assignment.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Propagator input
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The binary distance file, by its absolute path.
string: distance_file;

% A position-weighted sum of the distance matrix; the library recomputes it
% from the file and aborts on a mismatch (blackbox/pdisp_bb.cpp).
int: distance_checksum = sum (a, b in Site) (
    distance[a, b] * ((7919 * a + 104729 * b) mod 1000003)
);

% Every pair gets the same arguments, n_sites and the distance reference, so
% the library loads the matrix once. The pair's requirement is passed as a
% fixed variable instead.
%
% The annotation reaches the reference through a function: MiniZinc 2.11.0
% copies the unevaluated definition of a parameter named directly in a
% blackbox annotation into the FlatZinc.
string: distance_reference = "@" ++ distance_file ++ "#" ++ show(distance_checksum);
function list of string: pair_blackbox_args() = [show(n_sites), distance_reference];

% 1-based positions in one pair constraint's variable list:
% site[i], site[j], assigned[i, 1..n], assigned[j, 1..n], min_distance, and
% the fixed requirement of the pair.
function int: pair_assigned_index(1 .. 2: side, Site: a) = 2 + (side - 1) * n_sites + a;
int: pair_objective_index = 2 * n_sites + 3;
int: pair_requirement_index = 2 * n_sites + 4;

% Each pair of positions keeps its required distance and bounds the
% objective by its own distance.
constraint :: "Minimum distance per pair (blackbox)"
forall (k in Pair) (
    let {
        Position: i = pair_first[k];
        Position: j = pair_second[k];
    } in
    pair_distance_blackbox(
        [site[i], site[j]] ++
            [
                bool2int(assigned[i, a])
              | a in Site
            ] ++
            [
                bool2int(assigned[j, a])
              | a in Site
            ] ++
            [min_distance, requirement[i, j]],
    )
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Reason blueprint
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% * A site removed from one side depends on the other side's site and on
%   lb(min_distance). The requirement is fixed and needs no literal.
% * The upper bound of min_distance depends on both sites and on which sites
%   remain for each side.
% * Nothing raises a lower bound, and site is never changed directly.

% The literals that may explain a new upper bound for variable k.
function list of tuple(int, PropBnd): pair_upper_bound_reason(int: k) =
    if k = pair_objective_index then
        [(side, bound) | side in 1 .. 2, bound in PropBnd] ++ [
            (pair_assigned_index(side, a), PR_UB)
          | side in 1 .. 2,
            a in Site
        ]
    elseif k > 2 /\ k < pair_objective_index then
        % The other side: 2 for a boolean of side 1, 1 for side 2.
        [
            (if k <= 2 + n_sites then
                2
            else
                1
            endif, bound)
          | bound in PropBnd
        ] ++ [(pair_objective_index, PR_LB)]
    else
        []
    endif;

% The blueprint is the same for every pair, so it is computed once. It is
% one comprehension over the variable indices: a separate tuple literal for
% the min_distance entry crashes MiniZinc 2.11.0.
list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): pair_reason = [
    (k, [], pair_upper_bound_reason(k))
  | k in 1 .. pair_requirement_index
];

function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): pair_distance_blackbox_reason(
    list of var int: vs,
) = pair_reason;

% The C++ library, by the absolute path that software/install.sh writes to
% blackbox_libs.mzn.
predicate pair_distance_blackbox(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    pdisp_bb_lib,
    pair_blackbox_args(),
);
