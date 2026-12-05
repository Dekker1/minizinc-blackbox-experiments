% A generic LP-relaxation bounds propagator (blackboxes/lp_core.hpp, built by
% software/install.sh lp_relaxation).
%
% lp_relaxation(z, x, ...) states nothing new: the model must already make
% z = c.x and impose the rows. The propagator solves the LP relaxation over
% the current bounds of x with HiGHS and
%   - caps z by the LP bound, rounded down when maximising and up when
%     minimising, and fails when the LP is infeasible or its bound is worse
%     than the incumbent bound of z (lb(z) when maximising, ub(z) when
%     minimising);
%   - with reduced-cost fixing (rcf), tightens each x_j against that
%     incumbent bound.
% Every new bound is checked with exact integer arithmetic (weak duality on
% the rounded duals), so a numerically poor LP solve can only weaken it.
include "blackbox_libs.mzn";
include "experimental/blackbox.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Arguments
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Comma-separated integers.
function string: lp_join(array[int] of int: values) = join(",", [show(v) | v in values]);

% The eleven fzn_init arguments: column count, sense, objective, row senses
% ("L", "G" or "E" per row), right-hand sides, the matrix as compressed rows
% (starts, 1-based columns, coefficients), the declared column bounds (for
% the root basis) and the options. They are built by a function so that
% they are strings by the time they reach the annotation (libminizinc #1123).
function list of string: lp_blackbox_args(
    string: sense,
    array[int] of int: objective,
    array[int] of string: row_sense,
    array[int] of int: rhs,
    array[int, int] of int: matrix,
    array[int] of int: root_lb,
    array[int] of int: root_ub,
    string: options,
) =
    let {
        set of int: Rows = index_set_1of2(matrix);
        set of int: Cols = index_set_2of2(matrix);
        array[int] of int: row_size = [count (j in Cols) (matrix[i, j] != 0) | i in Rows];
        array[int] of int: starts = [sum (r in 1 .. k) (row_size[r]) | k in 0 .. length(Rows)];
    } in
    [
        show(length(Cols)),
        sense,
        lp_join(objective),
        join("", row_sense),
        lp_join(rhs),
        lp_join(starts),
        lp_join([j - min(Cols) + 1 | i in Rows, j in Cols where matrix[i, j] != 0]),
        lp_join([matrix[i, j] | i in Rows, j in Cols where matrix[i, j] != 0]),
        lp_join(root_lb),
        lp_join(root_ub),
        options,
    ];

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Reason blueprint
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Variable 1 is z, variables 2 .. n + 1 are the columns. The blueprint is
% dense, as an LP bound is: the cap on z cites both bounds of every column;
% with rcf, each column bound also cites every column bound and the
% incumbent bound of z. Chuffed, Huub and CP-SAT therefore explain each
% change by the current bounds of all columns, which for 0/1 columns means
% every fixed column. Gecode subscribes to every column bound (and to the
% incumbent with rcf). With rcf the blueprint has about 4 n^2 entries.
function list of tuple(int, PropBnd): lp_reason_literals(
    int: n_cols,
    bool: maximise,
    bool: rcf,
    int: k,
    PropBnd: changed,
) =
    let {
        PropBnd: incumbent = if maximise then
            PR_LB
        else
            PR_UB
        endif;
        bool: z_cap = k = 1 /\ changed != incumbent;
        bool: column = k > 1 /\ rcf;
    } in
    [(j, b) | j in 2 .. n_cols + 1, b in PropBnd where z_cap \/ column] ++ [(1, incumbent) | i in 1 .. 1 where column];

% A function returning a comprehension: libminizinc #1122 rules out tuple
% literals containing lists, and a parameter of this type rejects ragged
% inner lists in MiniZinc 2.11.0.
function list of tuple(int, list of tuple(int, PropBnd), list of tuple(int, PropBnd)): lp_reason(
    int: n_cols,
    bool: maximise,
    bool: rcf,
) =
    [
        (
            k,
            lp_reason_literals(n_cols, maximise, rcf, k, PR_LB),
            lp_reason_literals(n_cols, maximise, rcf, k, PR_UB),
        )
      | k in 1 .. n_cols + 1
    ];

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Propagator
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The library annotation goes on the blackbox_bounds call so that it can use
% this predicate's arguments. `start` is "warm" (from the root basis, which
% fzn_init computes from the declared bounds) or "cold". The library keeps
% one HiGHS object per blackbox instance and clears its solver state before
% every call ("reuse"), which gives the same output as a fresh object
% (tests/test_lp.cpp) at about half the cost.
predicate lp_relaxation(
    var int: objective_var,
    array[int] of var int: columns,
    bool: maximise,
    array[int] of int: objective,
    array[int] of string: row_sense,
    array[int] of int: rhs,
    array[int, int] of int: matrix,
    bool: rcf,
    string: start,
) =
    assert(
        length(objective) = length(columns) /\
        length(row_sense) = length(rhs) /\
        card(index_set_1of2(matrix)) = length(rhs) /\
        card(index_set_2of2(matrix)) = length(columns),
        "lp_relaxation: inconsistent dimensions",
    ) /\
    assert(start = "warm" \/ start = "cold", "lp_relaxation: start must be warm or cold") /\
    blackbox_bounds(
        [objective_var] ++ columns,
        [],
        lp_reason(length(columns), maximise, rcf),
    ) :: blackbox_dll(
        lp_bb_lib,
        lp_blackbox_args(
            if maximise then
                "max"
            else
                "min"
            endif,
            objective,
            row_sense,
            rhs,
            matrix,
            [lb(x) | x in columns],
            [ub(x) | x in columns],
            (if rcf then "rcf" else "bound" endif) ++ "," ++ start ++ ",reuse",
        ),
    );
