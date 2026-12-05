% Thermal-aware job scheduling with a learned temperature model, shared base.
%
% A processor runs one job per control step. Each step chooses which job runs,
% a frequency level and a fan level. A ReLU network, trained on a thermal
% simulation (train/train_nets.py), predicts the temperature after the step
% from the temperature before it, the frequency level, the fan level, the
% job's switching activity and the ambient temperature. The temperature must
% stay below a limit at every step, the fan has an energy budget, and the
% frequency may change by a bounded amount between steps. The objective is
% the total frequency, a proxy for throughput.
%
% This is Empirical Model Learning (Lombardi, Milano and Bartolini, AIJ 2017):
% the network is embedded as a constraint. The network is integer (quantised
% weights, floor divisions), so every formulation encodes exactly the same
% function, network_output below.
%
% Data: a network (nets/<net>.dzn) and an instance (instances/<net>/<name>.dzn)
% generated for that network. The instance carries, per step, a lower bound
% on the reachable temperature and exact bounds of every pre-activation over
% the step's input box, both found offline by enumeration
% (instances/generate.py). Every formulation gets them.
%
% The base model says nothing about how the network constraint propagates.
% Each wrapper defines thermal_step:
%   relu-dec-*.mzn      neuron by neuron (relu-neurons.mzn), three ReLU encodings
%   relu-bb-*.mzn       one blackbox bounds propagator per step
%   relu-value.mzn      one blackbox value propagator per step

include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Network data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Network inputs, in this order. Temperatures are in 0.1 degC, activity in
% percent.
enum Input = {Theta, Level, Fan, Activity, Ambient};

string: net_name;
int: n_layers;
int: n_neurons;
set of int: Layer = 1 .. n_layers;
set of int: Neuron = 1 .. n_neurons;

% z1 = w_input x + bias[1], h1 = floor(max(0, z1) / 2^shift[1]);
% zk = w_hidden[k] h(k-1) + bias[k], hk = floor(max(0, zk) / 2^shift[k]);
% theta_next = theta + floor((w_out . hL + b_out) / 2^s_out).
array[Layer] of int: shift;
array[Neuron, Input] of int: w_input;
array[2 .. n_layers, Neuron, Neuron] of int: w_hidden;
array[Layer, Neuron] of int: bias;
array[Neuron] of int: w_out;
int: b_out;
int: s_out;

% The box the network was trained on (train/train_nets.py).
array[Input] of int: trained_lower = [150, 0, 0, 40, 150];
array[Input] of int: trained_upper = [950, 20, 10, 100, 400];

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Instance data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% The network the instance was generated for.
string: instance_net;

int: n_steps;
set of int: Step = 1 .. n_steps;
set of int: Moment = 0 .. n_steps;

% One job per step.
set of int: Job = 1 .. n_steps;
array[Job] of int: activity;
% Two families: with fixed_order, job t runs in step t (a pure control
% problem: frequency and fan per step); otherwise the job order is chosen too
% (dispatching plus control).
bool: fixed_order;

int: max_level;
int: max_fan;
array[Step] of int: ambient;
int: theta_initial;
int: theta_max;
% Upper bound on the total fan level over all steps.
int: fan_budget;
% Largest change of frequency level between consecutive steps.
int: ramp_limit;

% Offline preprocessing (instances/generate.py), valid for every solution:
% theta[t] >= theta_lo[t], and for every step t, every point of the step's
% input box (theta[t - 1] in theta_lo[t - 1] .. theta_max, all levels, fans
% and activities, or the step's own activity with fixed_order) gives
% pre-activations within z_lo .. z_hi.
array[Moment] of int: theta_lo;
array[Step, Layer, Neuron] of int: z_lo;
array[Step, Layer, Neuron] of int: z_hi;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Instance made for this network"
assert(
    instance_net = net_name,
    "the instance was generated for network \(instance_net), not \(net_name)",
);

constraint :: "At least one step"
assert(n_steps >= 1, "n_steps must be positive, got \(n_steps)");

constraint :: "Levels inside the trained box"
assert(
    max_level in 0 .. trained_upper[Level] /\ max_fan in 0 .. trained_upper[Fan],
    "max_level must be in 0..\(trained_upper[Level]) and max_fan in 0..\(trained_upper[Fan])",
);

constraint :: "Activities inside the trained box"
assert(
    forall (j in Job) (
        activity[j] in trained_lower[Activity] .. trained_upper[Activity]
    ),
    "activities must be in \(trained_lower[Activity])..\(trained_upper[Activity])",
);

constraint :: "Ambient inside the trained box"
assert(
    forall (t in Step) (
        ambient[t] in trained_lower[Ambient] .. trained_upper[Ambient]
    ),
    "ambient temperatures must be in \(trained_lower[Ambient])..\(trained_upper[Ambient])",
);

constraint :: "Temperatures inside the trained box"
assert(
    theta_initial in trained_lower[Theta] .. theta_max /\ theta_max <= trained_upper[Theta],
    "need \(trained_lower[Theta]) <= theta_initial <= theta_max <= \(trained_upper[Theta])",
);

constraint :: "Reachable temperature bounds"
assert(
    theta_lo[0] = theta_initial /\
    forall (t in Moment) (
        theta_lo[t] in trained_lower[Theta] .. theta_max
    ),
    "theta_lo must start at theta_initial and stay in \(trained_lower[Theta])..theta_max",
);

constraint :: "Static bounds are intervals"
assert(
    forall (t in Step, k in Layer, j in Neuron) (
        z_lo[t, k, j] <= z_hi[t, k, j]
    ),
    "z_lo must not exceed z_hi",
);

constraint :: "Nonnegative budget and ramp"
assert(
    fan_budget >= 0 /\ ramp_limit >= 0,
    "fan_budget and ramp_limit must be nonnegative",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% The network as a function of fixed inputs
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% floor(a / 2^s), also for negative a (MiniZinc div truncates).
function int: floor_shift(int: a, int: s) =
    let {
        int: d = pow(2, s);
    } in
    if a >= 0 then
        a div d
    else
        -((-a + d - 1) div d)
    endif;

% floor(max(0, z) / 2^s)
function int: activation(int: z, int: s) = floor_shift(max(0, z), s);

function array[Neuron] of int: hidden_layer(int: k, array[Neuron] of int: h) =
    [
        activation(bias[k, j] + sum (i in Neuron) (w_hidden[k, j, i] * h[i]), shift[k])
      | j in Neuron
    ];

function array[Neuron] of int: hidden_from(int: k, array[Neuron] of int: h) =
    if k > n_layers then
        h
    else
        hidden_from(k + 1, hidden_layer(k, h))
    endif;

% The temperature after one step, for fixed inputs. Every formulation must
% agree with this function; the output item re-evaluates each solution with
% it.
function int: network_output(array[Input] of int: x) =
    let {
        array[Neuron] of int: h1 = [
            activation(bias[1, j] + sum (i in Input) (w_input[j, i] * x[i]), shift[1])
          | j in Neuron
        ];
        array[Neuron] of int: hl = hidden_from(2, h1);
    } in
    x[Theta] + floor_shift(b_out + sum (j in Neuron) (w_out[j] * hl[j]), s_out);

% Inputs of one step's network once the ambient temperature is folded into
% the layer-1 bias: theta, level, fan, activity.
int: n_step_inputs = card(Input) - 1;

function int: step_bias(Step: t, int: k, int: j) =
    if k = 1 then
        bias[1, j] + w_input[j, Ambient] * ambient[t]
    else
        bias[k, j]
    endif;

% The network of step t in the blackbox library's text format
% (blackboxes/nn_core.hpp, Net::parse): four inputs, ambient folded in, with
% the static bounds of that step. The library removes the neurons the static
% bounds make constant, as the decomposition does.
function string: step_network_text(Step: t) =
    join(
        ",",
        [
            show(v)
          | v in [n_step_inputs, n_layers, n_neurons] ++ shift ++ [s_out] ++ [
                w_input[j, i]
              | j in Neuron,
                i in Input
                    where i != Ambient
            ] ++ [step_bias(t, 1, j) | j in Neuron] ++ [
                v
              | k in 2 .. n_layers,
                v in [w_hidden[k, j, i] | j in Neuron, i in Neuron] ++ [bias[k, j] | j in Neuron]
            ] ++ w_out ++ [b_out, 1] ++ [z_lo[t, k, j] | k in Layer, j in Neuron] ++ [
                z_hi[t, k, j]
              | k in Layer,
                j in Neuron
            ]
        ],
    );

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

array[Step] of var Job: job;
array[Step] of var 0 .. max_level: level;
array[Step] of var 0 .. max_fan: fan;

% Activity of the job running in each step.
array[Step] of var min(activity) .. max(activity): step_activity = [activity[job[t]] | t in Step];

% Temperature at the end of each step (theta[0] is the initial temperature),
% between the reachable lower bound and the thermal limit.
array[Moment] of var trained_lower[Theta] .. theta_max: theta;

constraint :: "Reachable temperatures"
forall (t in Moment) (
    theta[t] >= theta_lo[t]
);

var 0 .. n_steps * max_level: total_level = sum(level);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Initial temperature"
theta[0] = theta_initial;

% Every job runs in exactly one step.
constraint :: "Each job once"
all_different(job);

constraint :: "Fixed job order"
if fixed_order then
    forall (t in Step) (
        job[t] = t
    )
endif;

constraint :: "Fan energy budget"
sum(fan) <= fan_budget;

% Frequency changes are rate limited.
constraint :: "Frequency ramp"
forall (t in Step where t > 1) (
    abs(level[t] - level[t - 1]) <= ramp_limit
);

% The learned dynamics. thermal_step is defined by the wrapper.
constraint :: "Learned thermal dynamics"
forall (t in Step) (
    thermal_step(t, theta[t - 1], level[t], fan[t], step_activity[t], theta[t])
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Search
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% Step by step, as a controller would: the job, then the highest frequency,
% then the least fan. The solve item is in search-*.mzn.
ann: step_search = seq_search(
    [
        seq_search(
            [
                int_search([job[t]], input_order, indomain_min),
                int_search([level[t]], input_order, indomain_max),
                int_search([fan[t]], input_order, indomain_min),
            ],
        )
      | t in Step
    ],
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% True when the reported temperatures follow the network exactly.
function bool: trajectory_follows_network() =
    forall (t in Step) (
        fix(theta[t]) = network_output(
            array1d(
                Input,
                [fix(theta[t - 1]), fix(level[t]), fix(fan[t]), activity[fix(job[t])], ambient[t]],
            ),
        )
    );

output [
    "{\"objective\": \(total_level), \"job\": \(job), \"level\": \(level), \"fan\": \(fan), ",
    "\"theta\": \(theta), \"network_check\": \(trajectory_follows_network())}\n",
];
