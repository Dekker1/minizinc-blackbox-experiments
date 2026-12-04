% Discrete wind farm layout: choose n_turbines of n_candidates sites.
%
% CP owns feasibility: exactly n_turbines chosen, and no two closer than the
% minimum spacing. On a candidate grid finer than that spacing, neighbouring
% candidates exclude each other, so this is a cardinality-constrained
% independent set. The blackbox owns the objective: annual energy production
% under a wake model (bb/windfarm.py, PyWake's IEA37 Case Study 1).
%
% This is the benchmark where the split is sharpest. Nothing about the wake model
% tells you which layouts are buildable, and nothing about the spacing rule tells
% you which buildable layout is best.
include "experimental/blackbox.mzn";
include "globals.mzn";

% --- instance ---------------------------------------------------------------
int: n_candidates;
int: n_turbines;
set of int: CAND = 1..n_candidates;

% Candidate pairs closer together than the minimum spacing, precomputed by
% gen_data.py. Each becomes one two-literal clause.
int: n_conflicts;
array[1..n_conflicts] of CAND: conflict_a;
array[1..n_conflicts] of CAND: conflict_b;

int: max_aep;                % domain for the scaled objective (FINDINGS.md #3b)

% --- blackbox wiring --------------------------------------------------------
string: bb_lib;
array[int] of string: bb_args;

% --- configuration ----------------------------------------------------------
int: SEARCH_BAB = 0;
int: SEARCH_LNS = 1;
int: search_mode;
int: lns_percentage;

% --- decisions --------------------------------------------------------------
% 0/1 rather than bool so the selection can be handed to the blackbox directly;
% its argument list must be `list of var int`.
array[CAND] of var 0..1: sel;

constraint sum(sel) = n_turbines;

% Two candidates too close together cannot both carry a turbine.
constraint forall(k in 1..n_conflicts)(
  sel[conflict_a[k]] + sel[conflict_b[k]] <= 1);

% --- objective --------------------------------------------------------------
function list of int: aep(list of int: xs) = [0];  % sizes the output
function list of var int: aep(list of var int: xs)
  ::minizinc_value_propagator
  ::blackbox_dll(bb_lib, bb_args);

% Declared and bound by a constraint, never `var int: o = aep(x)[1]` -- that form
% is rebuilt from the par overload in the .ozn and silently reports its stub
% value (FINDINGS.md #1).
array[1..1] of var 0..max_aep: energy;
constraint energy = array1d(1..1, aep(sel));

var 0..max_aep: objective = energy[1];

solve
  :: if search_mode == SEARCH_LNS then
       seq_search([
         int_search(sel, first_fail, indomain_max),
         relax_and_reconstruct(sel, lns_percentage),
       ])
     else
       int_search(sel, first_fail, indomain_max)
     endif
  maximize objective;

output [
  "selected = \([c | c in CAND where fix(sel[c]) == 1]);\n",
  "objective = \(objective);\n",
  "aep_mwh = \(objective / 100.0);\n",
];
