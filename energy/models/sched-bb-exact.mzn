% The library path comes from blackbox_libs.mzn, which software/install.sh
% writes with the absolute path of the installed library on this machine.
include "blackbox_libs.mzn";
% The energetic-reasoning blackbox with exact energies (blackbox_dll).
include "sched-energy-bb.mzn";

predicate energy_resource(list of var int: vs) :: minizinc_bounds_propagator :: blackbox_dll(
    energy_bb_lib,
    energy_blackbox_args(),
);
