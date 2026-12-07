/***
  The propagator of the automatic LP relaxation (stdlib/stdlib_lp_relax.mzn).
  The compiler includes this file, together with experimental/blackbox.mzn
  when the model does not include it already, only when the relaxation is
  enabled, and after it has extracted the LP. It is not part of the standard
  library, so that the blackbox predicates keep their FlatZinc declarations.
*/

/** @group stdlib.lp_relax
  The propagator the compiler adds. Not meant to be called from a model.
  \a objective is the objective variable (0 for satisfaction problems),
  \a columns the linked variables, \a args the LP in the format of
  `software/lp-relax/README.md`, \a reason the flat reason blueprint of
  `fzn_blackbox_bounds` and \a library the propagator library ("" for the
  installed liblp_relax).
*/
predicate mzn_lp_relaxation(
	var int: objective,
	array [int] of var int: columns,
	array [int] of string: args,
	array [int] of int: reason,
	string: library,
) = fzn_blackbox_bounds([objective] ++ columns, [], reason) :: blackbox_dll(
	if library = "" then
		mzn_resolve_blackbox_source("../../../lib/liblp_relax", true)
	else
		library
	endif,
	args,
);
