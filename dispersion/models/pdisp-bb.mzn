% p-dispersion with one blackbox minimum-distance propagator over all
% positions (Gecode only in this experiment).
%
% Adapted from projects/p-dispersion-blackbox/models/pdisp-blackbox{,-cpp}.mzn.
% The constraint reads site and the assignment booleans of
% pdisp-assignment.mzn, prunes assignment booleans, and tightens the upper
% bound of min_distance (forward checking). Its reason blueprint must cite
% every position for every removal, which is harmless in Gecode but makes
% Chuffed's nogoods nearly useless; pdisp-bbpair.mzn posts the rule per pair.
%
% The distance matrix reaches the library by reference, as in
% pdisp-bbpair.mzn, from the companion data file <instance>.bb.dzn.
include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";
include "pdisp-assignment.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Propagator input
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The instance data travels as annotation arguments, which the library gets
% in fzn_init. The requirement matrix is row-major and comma-separated text.
%
% This is a function rather than a parameter because MiniZinc 2.11.0 copies
% the defining expression of a parameter named in a blackbox annotation into
% the FlatZinc without evaluating it.
string: distance_file;

int: distance_checksum = sum (a, b in Site) (
    distance[a, b] * ((7919 * a + 104729 * b) mod 1000003)
);

function list of string: blackbox_args() =
    [
        show(n_sites),
        show(n_selected),
        "@" ++ distance_file ++ "#" ++ show(distance_checksum),
        join(",", [show(requirement[i, j]) | i, j in Position]),
    ];

% 1-based positions in the propagator's variable list:
% site[1..p], then assigned[1..p, 1..n] row by row, then min_distance.
function int: site_index(Position: i) = i;
function int: assigned_index(Position: i, Site: a) = n_selected + (i - 1) * n_sites + a;
int: objective_index = n_selected + n_selected * n_sites + 1;

constraint :: "Minimum distance (blackbox)"
min_distance_blackbox(
    site ++ [bool2int(assigned[i, a]) | i in Position, a in Site] ++ [min_distance],
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Reason blueprint
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The blueprint names, for each returned bound, every input bound it may
% depend on. Gecode subscribes only to the named bounds, and a lazy clause
% generation solver (Chuffed) turns them into explanations. The default
% blueprint names every bound for every output, which would be quadratic in
% the p * n input variables.
%
% * assigned[j, b] <= 0 depends on which other positions are assigned (both
%   bounds of site[i], i != j) and on lb(min_distance).
% * The upper bound of min_distance depends on which positions are assigned
%   and on which sites remain for the others (ub of every assignment boolean).
% * Nothing raises a lower bound, and site is never changed directly.

% Both bounds of site for every position except j (j = 0 keeps all of them).
function list of tuple(int, PropBnd): site_bounds_except(int: j) =
    [(site_index(i), bound) | i in Position where i != j, bound in PropBnd];

% The literals that may explain a new upper bound for variable k.
function list of tuple(int, PropBnd): upper_bound_reason(int: k) =
    if k = objective_index then
        site_bounds_except(0) ++ [(assigned_index(j, b), PR_UB) | j in Position, b in Site]
    elseif k > n_selected then
        % An assignment boolean of position j = (k - n_selected - 1) div n_sites + 1.
        site_bounds_except((k - n_selected - 1) div n_sites + 1) ++ [(objective_index, PR_LB)]
    else
        []
    endif;

% One comprehension over the variable indices. Writing the min_distance entry
% as a separate tuple literal crashes MiniZinc 2.11.0.
function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): min_distance_blackbox_reason(
    list of var int: vs,
) = [(k, [], upper_bound_reason(k)) | k in 1 .. objective_index];

% The C++ library, by the absolute path that software/install.sh writes to
% blackbox_libs.mzn.
predicate min_distance_blackbox(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    pdisp_bb_lib,
    blackbox_args(),
);
