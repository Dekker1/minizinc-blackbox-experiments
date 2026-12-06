% Steady-state evaluation of a policy at flattening time (par only).
%
% Mirrors evaluate.stable and blackboxes/queue_bb.cpp operation by
% operation, so that the scaled integers wq = ceil(scale * Wq) and
% b = floor(scale * B) of a policy are the same in the table, the blackbox and
% the Python reference (tests/test_queueing.py checks every table row).
%
% Segment i (0-based) holds the states k_i .. k_{i+1} - 1 and has ratio
% r = lambda / ((i + 1) mu). e_i is the unnormalised probability of state
% k_i, in log space shifted by the largest logarithm. See ../evaluate.py for
% the derivation of the segment sums.

% Segments whose ratio is within this distance of 1 are summed state by state.
float: near_one = 0.25;

% Ratio of segment i: lambda / ((i + 1) mu).
function float: segment_ratio(int: arrival, int: mu, int: i) = int2float(arrival) / int2float((i + 1) * mu);

% Unnormalised log-probabilities of k_0, ..., k_N: a_0 = 0 and
% a_{i+1} = a_i + (k_{i+1} - k_i) ln r_i, accumulated left to right.
function array[int] of float: log_masses(int: arrival, int: mu, array[int] of int: ks) =
    let {
        int: n = length(ks) - 1;
    } in
    [
        sum (j in 0 .. i - 1) (
            int2float(ks[j + 2] - ks[j + 1]) * ln(segment_ratio(arrival, mu, j))
        )
      | i in 0 .. n
    ];

% (rest, hq) of a segment summed state by state: rest = sum r^m e_i and
% hq = sum (m - 1) r^m e_i over m = 1 .. d - 1, with t = r^m e_i.
function tuple(float, float): near_one_sums(float: r, int: d, int: m, float: t, float: rest, float: hq) =
    if m >= d then
        (rest, hq)
    else
        let {
            float: t_next = t * r;
        } in
        near_one_sums(r, d, m + 1, t_next, rest + t_next, hq + int2float(m - 1) * t_next)
    endif;

% (rest, hq) of segment i with e = e_i, e_next = e_{i+1}, d = k_{i+1} - k_i.
function tuple(float, float): segment_sums(float: r, int: d, float: e, float: e_next) =
    if d = 1 then
        (0.0, 0.0)
    elseif abs(r - 1.0) < near_one then
        near_one_sums(r, d, 1, e, 0.0, 0.0)
    else
        (
            (e * r - e_next) / (1.0 - r),
            (r * r * e - int2float(d - 1) * e_next + int2float(d - 2) * r * e_next) / ((1.0 - r) * (1.0 - r)),
        )
    endif;

% Scaled (wq, b) of policy k = (k_0, ..., k_{N-1}); k_N = size.
function tuple(int, int): policy_value(
    int: size,
    int: arrival,
    int: mu,
    int: scaling,
    array[int] of int: k,
) =
    let {
        int: n = length(k);
        array[1 .. n + 1] of int: ks = k ++ [size];
        array[int] of float: loga = log_masses(arrival, mu, ks);
        float: m = max(loga);
        array[1 .. n + 1] of float: e = [exp(a - m) | a in loga];
        array[1 .. n] of tuple(float, float): sums = [
            segment_sums(segment_ratio(arrival, mu, i - 1), ks[i + 1] - ks[i], e[i], e[i + 1])
          | i in 1 .. n
        ];
        % Mass of every state but the capacity, and the expected queue length
        % (unnormalised); c = k_i - i customers wait at state k_i.
        float: z = sum (i in 1 .. n) (e[i] + sums[i].1);
        float: lq = sum (i in 1 .. n) (int2float(ks[i] - (i - 1)) * (e[i] + sums[i].1) + sums[i].2) + int2float(
            size - n,
        ) * e[n + 1];
        float: wq = lq / (int2float(arrival) * z);
        float: ps = e[n + 1] / (z + e[n + 1]);
        float: x = int2float(scaling * (n * mu - arrival));
    } in
    (ceil(int2float(scaling) * wq), floor((x + int2float(scaling * arrival) * ps) / int2float(mu)));
