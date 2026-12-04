% Bounds blackbox (experimental/blackbox.mzn): integer variables only.
% The library gets [lb_1, ub_1, ..., lb_n, ub_n] and returns tightened bounds
% in the same layout. Each bound change is explained, lazily, by the reason
% blueprint in flat_reason. Huub subscribes only to the bounds the blueprint
% mentions. Only `blackbox_dll` is supported.

predicate fzn_blackbox_bounds(
	array[int] of var int: int_input,
	array[int] of var float: float_input,
	array[int] of int: flat_reason,
) = assert(
	length(float_input) == 0,
	"Huub does not support floating-point blackbox propagators.",
	huub_blackbox_bounds(int_input, flat_reason)
);

predicate huub_blackbox_bounds(
	array[int] of var int: int_input,
	array[int] of int: flat_reason,
);
