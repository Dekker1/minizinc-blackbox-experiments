% Baseline: exact compact piecewise-linear encoding of the arrival function.
%
% The arrival function of arc (i, j) is given as segments (*-pwl.dzn): from
% time b_k up to the next segment, arr(t) = ceil((P_k t + Q_k) / R_k), with
% R_k > 0 and P_k >= 0. For an integer reach[j], reach[j] >= arr(t) holds
% exactly when R_k reach[j] >= P_k t + Q_k. Segment k with end e_k gives
%   before /\ leave[i] >= b_k  ->  R_k reach[j] >= P_k min(leave[i], e_k) + Q_k,
% which is valid because arr is nondecreasing (for leave[i] > e_k the right
% side is arr(e_k) <= arr(leave[i])) and exact on the segment. It is bounds
% consistent: lb(reach[j]) becomes arr(lb leave[i]) from the segment holding
% lb(leave[i]), and an upper bound on reach[j] below arr(e_k) forces min =
% leave[i] and bounds leave[i] inside segment k. The size is one half-reified
% linear inequality (and one min) per segment: independent of the horizon for
% piecewise-linear (IGP) travel times; one segment per run of constant
% transition time for the sine family.

include "td-base.mzn";

array[Node, Node] of int: seg_first;
array[Node, Node] of int: seg_count;
array[int] of int: seg_start;
array[int] of int: seg_p;
array[int] of int: seg_q;
array[int] of int: seg_r;

constraint :: "Valid segments"
assert(
    forall (i, j in Node where arc_ok[i, j]) (
        seg_count[i, j] >= 1 /\
        seg_start[seg_first[i, j]] = depart_lo(i) /\
        forall (s in seg_first[i, j] .. seg_first[i, j] + seg_count[i, j] - 1) (
            seg_r[s] >= 1 /\ seg_p[s] >= 0
        )
    ),
    "every allowed arc needs segments from its earliest departure, with R > 0 and P >= 0",
);

% Last departure time covered by segment s of arc (i, j).
function int: seg_end(Node: i, Node: j, int: s) =
    if s = seg_first[i, j] + seg_count[i, j] - 1 then
        depart_hi(i)
    else
        seg_start[s + 1] - 1
    endif;

% leave[i] clamped to b .. e. Clamping on the right keeps the inequality
% valid after the segment; clamping on the left makes it fail as soon as
% arr(b) exceeds ub(reach[j]), which refutes leave[i] >= b. Each side
% disappears when it is outside the window.
function var int: clamped_leave(Node: i, int: b, int: e) =
    let {
        var int: low = if b <= depart_lo(i) then
            leave[i]
        else
            max(leave[i], b)
        endif;
    } in
    if e >= depart_hi(i) then
        low
    else
        min(low, e)
    endif;

% arr(b) for segment s: its value at its own start.
function int: seg_arrival_at_start(int: s) = -((-(seg_p[s] * seg_start[s] + seg_q[s])) div seg_r[s]);

% reach[j] raised to a constant, when the constant is above its domain.
function var int: raised_reach(Node: j, int: a) =
    if a <= lb(reach[j]) then
        reach[j]
    else
        max(reach[j], a)
    endif;

predicate time_dependent_transition(Node: i, Node: j, var bool: directly_before) =
    forall (s in seg_first[i, j] .. seg_first[i, j] + seg_count[i, j] - 1) (
        let {
            int: b = seg_start[s];
            int: e = seg_end(i, j, s);
            % Forward: exact lower bound on reach[j], and refutation of
            % leave[i] >= b.
            constraint :: "pwl segment forward bound"
            (if s = seg_first[i, j] then directly_before else directly_before /\ leave[i] >= b endif) ->
                seg_r[s] * reach[j] >= seg_p[s] * clamped_leave(i, b, e) + seg_q[s];
            % Backward: the latest departure for ub(reach[j]), whatever the
            % segment of lb(leave[i]). Valid for leave[i] < b as well, since
            % P (leave[i]) + Q <= P b + Q <= R arr(b) when P >= 0.
            constraint :: "pwl segment backward bound"
            if seg_p[s] > 0 /\ s > seg_first[i, j] then
                directly_before ->
                    seg_r[s] * raised_reach(j, seg_arrival_at_start(s)) >=
                    seg_p[s] * (if e >= depart_hi(i) then leave[i] else min(leave[i], e) endif) + seg_q[s]
            else
                true
            endif;
        } in
        true
    );
