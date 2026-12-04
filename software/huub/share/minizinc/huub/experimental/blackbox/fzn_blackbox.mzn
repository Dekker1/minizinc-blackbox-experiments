% Value blackbox (experimental/blackbox.mzn): integer inputs and outputs only.
% The outputs are fixed to the values returned by the `blackbox_dll` library
% once all inputs are fixed.

predicate fzn_blackbox(
	array[int] of var int: int_input,
	array[int] of var float: float_input,
	array[int] of var int: int_output,
	array[int] of var float: float_output
) = assert(
	length(float_input) == 0 /\ length(float_output) == 0,
	"Huub does not support floating-point blackbox propagators.",
	huub_blackbox(int_input, int_output)
);

predicate huub_blackbox(
	array[int] of var int: int_input,
	array[int] of var int: int_output,
);
