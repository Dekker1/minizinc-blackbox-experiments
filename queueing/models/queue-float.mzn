% Queueing control, Terekhov and Beck's PSums model with float variables
% (JAIR 2008, Figure 2). Gecode only: Chuffed, Huub and CP-SAT have no float
% variables.
%
% Per segment i (states k_i .. k_{i+1} - 1, ratio r = lambda / ((i + 1) mu),
% length d_i = k_{i+1} - k_i): P(k_i) is the probability of state k_i,
% PSums(k_i) that of the segment. The closed forms, eqs. (14)-(17) and (9):
%
%   P(k_{i+1})  = r^{d_i} P(k_i)
%   PSums(k_i)  = (P(k_i) - P(k_{i+1})) / (1 - r)          (r != 1)
%   L(k_i)      = k_i PSums(k_i)
%                 + (r P(k_i) - d_i P(k_{i+1}) + r (d_i - 1) P(k_{i+1})) / (1 - r)^2
%   sum PSums(k_i) + P(k_N) = 1
%   F = sum_i i (PSums(k_{i-1}) - P(k_{i-1}) + P(k_i)),  B = N - F
%   Wq = L / (lambda (1 - P(k_N))) - 1 / mu
%
% PSums is written linearly in the P variables (the paper's eq. (14) uses
% P(k_i)(1 - r^d) / (1 - r), the same value), which gives interval
% propagation fewer occurrences to lose precision on. The paper's auxiliary
% beta-sum constraints are implied by these and left out. The objective is
% channelled to the scaled integer wq = ceil(scale * Wq) shared by every
% formulation.

include "queue-float-common.mzn";

constraint :: "Floats stay finite"
assert(
    forall (i in Point) (
        int2float(capacity) * abs(ln(ratio[i])) < 600.0
    ),
    "r^S would overflow double precision",
);

predicate queue_policy(array[int] of var int: k, var int: wq) =
    let {
        int: n = workers;
        % Switching points with k_N = S appended.
        array[0 .. n] of var int: ks = array1d(0 .. n, [k[i] | i in Point] ++ [capacity]);
        % Segment lengths.
        array[Point] of var 1 .. capacity: d = [i: ks[i + 1] - ks[i] | i in Point];
        % Probability of each switching point and of each segment.
        array[0 .. n] of var 0.0 .. 1.0: p;
        array[Point] of var 0.0 .. 1.0: psums;
        % Powers r_i^{d_i}, by element over the par powers: the pinned Gecode
        % is built without MPFR, so it has no float exp, ln or pow with a
        % variable exponent.
        array[Point] of var float: power = [ i:
            if ratio[i] = 1.0 then
                1.0
            else
                bounded_element([pow(ratio[i], int2float(e)) | e in 1 .. capacity - workers + 1], d[i])
            endif
          | i in Point
        ];
        array[Point] of var 0.0 .. int2float(capacity): segment_length = [ i:
            if ratio[i] = 1.0 then
                int2float(ks[i]) * psums[i] + p[i] * int2float(d[i]) * (int2float(d[i]) - 1.0) / 2.0
            else
                int2float(ks[i]) * psums[i] + (ratio[i] * p[i] - int2float(d[i]) * p[i + 1] + ratio[i] * (int2float(
                    d[i],
                ) - 1.0) * p[i + 1]) / ((1.0 - ratio[i]) * (1.0 - ratio[i]))
            endif
          | i in Point
        ];
        var 0.0 .. int2float(capacity): customers = sum (i in Point) (segment_length[i]) + int2float(capacity) * p[n];
        var 0.0 .. int2float(n): front = sum (i in 1 .. n) (int2float(i) * (psums[i - 1] - p[i - 1] + p[i]));
        % 1 - P(k_N) >= P(k_N - 1) = P(k_N) / r_N, so 1 - P(k_N) >= 1 / (1 + r_N);
        % the bound keeps the divisor away from 0.
        var 0.5 / (1.0 + ratio[n - 1]) .. 1.0: not_blocked = 1.0 - p[n];
        var int2float(wq_min - 1) / int2float(scale) .. int2float(wq_max + 1) / int2float(scale): wait = customers /
            (int2float(arrival_rate) * not_blocked) - 1.0 / int2float(service_rate);
    } in
    forall (i in Point) (
        p[i + 1] = power[i] * p[i]
    ) /\
    forall (i in Point) (
        if ratio[i] = 1.0 then
            psums[i] = p[i] * int2float(d[i])
        else
            psums[i] = (p[i] - p[i + 1]) / (1.0 - ratio[i])
        endif
    ) /\
    sum (i in Point) (psums[i]) + p[n] = 1.0
    % B = N - F >= Bl.
    /\
    int2float(n) - front >= int2float(back_room_min)
    % wq = ceil(scale * Wq), up to interval width.
    /\
    int2float(wq) >= int2float(scale) * wait /\
    int2float(wq) <= int2float(scale) * wait + 1.0;
