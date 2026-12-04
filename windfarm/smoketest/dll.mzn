% Same blackbox program as objective.mzn, reached through bb/bbshim.c instead
% of the exec transport. Six zeroes => -(1+4+9+16+25+36) = -91.
%
% Throughput comparison (FINDINGS.md #2) -- drop the `x = [...]` constraint and:
%   minizinc --solver gecode --time-limit 10000 -a dll.mzn 2>&1 >/dev/null \
%     | grep -c calls=
include "experimental/blackbox.mzn";

array[1..6] of var 0..9: x;

function list of int: score(list of int: xs) = [0];
function list of var int: score(list of var int: xs)
  ::minizinc_value_propagator
  ::blackbox_dll("bbshim", ["python3", "bb_quad.py"]);

array[1..1] of var -2000..0: r;
constraint r = array1d(1..1, score(x));

constraint x = [0, 0, 0, 0, 0, 0];

solve satisfy;
output ["obj=\(r[1])\n"];
