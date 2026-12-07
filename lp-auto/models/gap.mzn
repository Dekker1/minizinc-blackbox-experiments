% Generalised assignment, lp-relaxation/models/gap.mzn with the annotations
% of the automatic LP relaxation: with default=exclude, the LP holds the rows
% of gap-lp.mzn (one agent per job, capacity) and the objective. Without
% --lp-relax the annotations have no effect, and the FlatZinc is that of the
% original (tests/test_models.py checks it).
%
% The original header follows.
%
% Generalised assignment: shared formulation, search and output.
%
% This is the base model, without a solve item. gap-max.mzn (OR-Library
% gap1 to gap12, profits) and gap-min.mzn (gapa to gapd, costs) add the
% objective. gap-lp.mzn, given as a further model file, adds the LP
% blackbox, so the plain and blackbox models run the same search. Implied
% constraints and the search are switched by optional parameters (set with
% -D or a data file such as variants/rootcut.dzn) for the variant study.
include "globals.mzn";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

int: n_agents;
int: n_jobs;
set of int: Agent = 1 .. n_agents;
set of int: Job = 1 .. n_jobs;
% "max": value is a profit to maximise; "min": a cost to minimise.
string: objective_sense;
array[Agent, Job] of int: value;
array[Agent, Job] of int: resource;
array[Agent] of int: capacity;
% For validation only, never read by the model: the proved optimum (0 if
% unknown) and the best value known from the literature.
int: known_optimum;
int: best_known;
% Root LP duals for the root cut, written by instances/published.py, for
% the problem as a maximisation (costs negated): free on the job rows,
% non-negative on the agent rows.
int: root_dual_scale;
array[Job] of int: root_dual_job;
array[Agent] of int: root_dual_agent;

% Each switch is an optional parameter, so -D can set it; unset, it takes
% the default after `default`.
opt bool: root_cut;
bool: use_root_cut = root_cut default false;
% Whether the objective is also stated per job, through element constraints
% on the assigned agent (the linear form over assign is always there).
opt bool: element_objective;
bool: use_element_objective = element_objective default true;
% "regret": the job whose two best remaining values differ most, given its
% best agent; "wdeg": dom/wdeg on the agents, smallest agent first;
% "input": jobs in order, best agent first.
opt string: search;
string: search_order = search default "regret";

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Validation
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

constraint :: "Valid sizes"
assert(n_agents >= 1 /\ n_jobs >= 1, "gap: need at least one agent and one job");
constraint :: "Valid sense"
assert(objective_sense = "max" \/ objective_sense = "min", "gap: objective_sense must be max or min");
constraint :: "Valid data"
assert(
    forall (i in Agent, j in Job) (
        value[i, j] >= 0 /\ resource[i, j] >= 0
    ),
    "gap: values and resources must be non-negative",
);
constraint :: "Values within 32 bits"
assert(sum(value) < 2 ^ 30, "gap: the total value must stay within 32 bits");
constraint :: "Valid root duals"
assert(
    forall (i in Agent) (
        root_dual_agent[i] >= 0
    ) /\
    root_dual_scale >= 1,
    "gap: agent duals must be non-negative and the scale positive",
);
constraint :: "Valid search"
assert(
    search_order = "regret" \/ search_order = "wdeg" \/ search_order = "input",
    "gap: search must be regret, wdeg or input",
);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Derived data
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

bool: maximise = objective_sense = "max";
% +1 when maximising, -1 when minimising: sign * value is the value of the
% problem as a maximisation.
int: sign = if maximise then
    1
else
    -1
endif;

% Agents that can take a job on their own.
function set of int: allowed(Job: j) = {i | i in Agent where resource[i, j] <= capacity[i]};
constraint :: "Every job has an agent"
assert(forall (j in Job) (
    allowed(j) != {}
), "gap: some job fits no agent");

% The best and the worst value of each job over its allowed agents.
array[Job] of int: best_value = [
    if maximise then
        max (i in allowed(j)) (value[i, j])
    else
        min (i in allowed(j)) (value[i, j])
    endif
  | j in Job
];
array[Job] of int: worst_value = [
    if maximise then
        min (i in allowed(j)) (value[i, j])
    else
        max (i in allowed(j)) (value[i, j])
    endif
  | j in Job
];
% What assigning job j to agent i gives up against the job's best agent.
array[Agent, Job] of int: loss_of = array2d(
    Agent,
    Job,
    [sign * (best_value[j] - value[i, j]) | i in Agent, j in Job],
);

% Root cut: integer duals Y_j (job rows) and Y_i >= 0 (agent rows) with
% scale S give reduced costs D_ij = S sign v_ij - Y_j - Y_i r_ij, and for
% every assignment x, S sign v.x = Y.Ax + D.x <= Y.b + D.x (weak duality).
array[Agent, Job] of int: root_reduced_cost = array2d(
    Agent,
    Job,
    [
        root_dual_scale * sign * value[i, j] - root_dual_job[j] - root_dual_agent[i] * resource[i, j]
      | i in Agent,
        j in Job
    ],
);
int: root_cut_rhs = sum(root_dual_job) + sum (i in Agent) (root_dual_agent[i] * capacity[i]);

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Decision variables
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

array[Job] of var Agent: agent;
% assign[i, j] = 1 iff job j goes to agent i (0/1 integers: the LP columns).
array[Agent, Job] of var 0 .. 1: assign;
% Value given up on each job against its best agent.
array[Job] of var 0 .. max(loss_of): loss;
% The objective: total profit (maximisation) or total cost (minimisation).
var min(sum(best_value), sum(worst_value)) .. max(sum(best_value), sum(worst_value)): total_value;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Constraints
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% A job only goes to an agent that can hold it.
constraint :: "Allowed agents"
forall (j in Job) (
    agent[j] in allowed(j)
);

% The 0/1 view of the assignment; each job has exactly one agent.
constraint :: "Channel"
forall (i in Agent, j in Job) (
    assign[i, j] = bool2int(agent[j] = i)
);
constraint :: "One agent per job"
implied_constraint(forall (j in Job) (
    sum (i in Agent) (assign[i, j]) = 1
)) :: lp_include;

% Each agent's capacity bounds the resources of its jobs.
constraint :: "Capacity"
forall (i in Agent) (
    sum (j in Job) (resource[i, j] * assign[i, j]) <= capacity[i]
) :: lp_include;

% The objective, linear over assign.
constraint :: "Total value"
(total_value = sum (i in Agent, j in Job) (value[i, j] * assign[i, j])) :: lp_include;

% The loss on each job, from its agent.
constraint :: "Loss per job"
forall (j in Job) (
    loss[j] = [loss_of[i, j] | i in Agent][agent[j]]
);

% The objective again, through the losses.
constraint :: "Objective by job"
if use_element_objective then
    implied_constraint(total_value = sum(best_value) - sign * sum(loss))
endif;

% Reduced-cost fixing with the root LP duals, as one linear constraint.
constraint :: "Root LP cut"
if use_root_cut then
    implied_constraint(
        root_dual_scale * sign * total_value - sum (i in Agent, j in Job) (root_reduced_cost[i, j] * assign[i, j]) <=
            root_cut_rhs,
    )
endif;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Search
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

% max_regret looks at the two smallest values of loss, that is the two best
% remaining agents of a job; indomain_min then picks its best agent.
ann: gap_search = if search_order = "regret" then
    seq_search([int_search(loss, max_regret, indomain_min), int_search(agent, input_order, indomain_min)])
elseif search_order = "wdeg" then
    int_search(agent, dom_w_deg, indomain_min)
else
    seq_search([int_search(loss, input_order, indomain_min), int_search(agent, input_order, indomain_min)])
endif;

%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% Output
%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

output ["{\"objective\": \(total_value), \"agent\": \(agent)}\n"];
