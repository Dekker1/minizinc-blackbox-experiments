% The library path comes from blackbox_libs.mzn, which software/install.sh
% writes with the absolute path of the installed library on this machine.
include "blackbox_libs.mzn";
% The energetic-reasoning blackbox in weak mode: the same windows and rules,
% but each task counts as lb(duration) * lb(height), like a standard
% cumulative. The ablation that separates energetic reasoning from the exact
% energy.
include "sched-energy-bb.mzn";

predicate energy_resource(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    energy_bb_lib,
    energy_blackbox_args() ++ ["weak"],
);
