% Queueing control, float model on unnormalised probabilities (Gecode only).
%
% A reformulation of the PSums model (queue-float.mzn) found while building
% this prototype; it propagates faster and prunes more:
%
% - unnormalised probabilities u_i of the switching points with u_0 = 1, so
%   that u_{i+1} = r_i^{d_i} u_i is a forward chain. The PSums model's
%   normalisation sum P = 1 closes a cycle around which interval propagation
%   creeps in many small steps;
% - B >= Bl through flow balance, F = lambda (1 - P(S)) / mu, as the linear
%   constraint (lambda - (N - Bl) mu) Z <= (N - Bl) mu u_N, where Z is the
%   mass of every state but S;
% - Wq = Lq / (lambda Z), with Lq the expected number of waiting customers,
%   a sum of non-negative terms (no subtraction of 1 / mu).
%
% Per segment i (states k_i .. k_{i+1} - 1, ratio r, length d), the
% segment's states beyond k_i hold rest = u_i R(d) and its waiting customers
% beyond c = k_i - i per state hold hq = u_i H(d), with the par sums
% R(d) = sum_{m=1}^{d-1} r^m and H(d) = sum_{m=1}^{d-1} (m - 1) r^m taken by
% element on d, like the power r^d:
%
%   u_{i+1} = r^{d_i} u_i
%   Lq = sum_i ((k_i - i)(u_i + rest_i) + hq_i) + (S - N) u_N
%
% Element on precomputed sums avoids the closed forms' cancellation near
% r = 1, where interval propagation lost the value (a first version with
% the closed forms failed at the root of a feasible instance).

include "queue-float-common.mzn";

% Largest log of an unnormalised probability.
float: log_mass_max = int2float(capacity) * max([abs(ln(ratio[i])) | i in Point]);

constraint :: "Floats stay finite"
assert(
    log_mass_max < 600.0,
    "unnormalised probabilities would overflow double precision",
);

predicate queue_policy(array[int] of var int: k, var int: wq) =
    let {
        int: n = workers;
        float: u_max = exp(log_mass_max);
        array[0 .. n] of var int: ks = array1d(0 .. n, [k[i] | i in Point] ++ [capacity]);
        array[Point] of var 1 .. capacity: d = [i: ks[i + 1] - ks[i] | i in Point];
        % r^d, R(d) and H(d) by element over par tables (the pinned Gecode has
        % no MPFR, hence no float pow with a variable exponent).
        int: d_max = capacity - workers + 1;
        array[Point] of var float: power = [ i:
            bounded_element([pow(ratio[i], int2float(e)) | e in 1 .. d_max], d[i])
          | i in Point
        ];
        array[Point] of var float: rest_factor = [ i:
            bounded_element([sum (m in 1 .. e - 1) (pow(ratio[i], int2float(m))) | e in 1 .. d_max], d[i])
          | i in Point
        ];
        array[Point] of var float: wait_factor = [ i:
            bounded_element(
                [sum (m in 1 .. e - 1) (int2float(m - 1) * pow(ratio[i], int2float(m))) | e in 1 .. d_max],
                d[i],
            )
          | i in Point
        ];
        array[0 .. n] of var 0.0 .. u_max: u;
        array[Point] of var 0.0 .. u_max * int2float(capacity): rest;
        array[Point] of var 0.0 .. u_max * int2float(capacity * capacity): hq;
        var 0.0 .. u_max * int2float(capacity + 1): mass;
        var 0.0 .. u_max * int2float((capacity + 1) * capacity): queue;
        var int2float(wq_min - 1) / int2float(scale) .. int2float(wq_max + 1) / int2float(scale): wait;
    } in
    u[0] = 1.0 /\
    forall (i in Point) (
        u[i + 1] = power[i] * u[i]
    ) /\
    forall (i in Point) (
        rest[i] = rest_factor[i] * u[i] /\ hq[i] = wait_factor[i] * u[i]
    ) /\
    mass = sum (i in Point) (u[i] + rest[i]) /\
    queue = sum (i in Point) (int2float(ks[i] - i) * (u[i] + rest[i]) + hq[i]) + int2float(capacity - n) * u[n]
    % B >= Bl by flow balance, linear in the masses.
    /\
    int2float(arrival_rate - (n - back_room_min) * service_rate) * mass <= int2float(
        (n - back_room_min) * service_rate,
    ) * u[n] /\
    wait * int2float(arrival_rate) * mass = queue
    % wq = ceil(scale * Wq), up to interval width.
    /\
    int2float(wq) >= int2float(scale) * wait /\
    int2float(wq) <= int2float(scale) * wait + 1.0;
