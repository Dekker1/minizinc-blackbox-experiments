% Blackbox implementations of Spread and Gini for the jobshop models.
%
%   mode 666  spread_BB / gini_BB          bounds propagator written in MiniZinc
%                                          (../blackboxes/*_lb.mzn, run by the
%                                          MiniZinc evaluator)
%   mode 333  spread_BB_val / gini_BB_val  value blackbox written in C++, run
%                                          once all of X is fixed
%
% The library paths come from blackbox_libs.mzn, which software/install.sh
% writes with the absolute paths of software/install/lib on this machine.
include "experimental/blackbox.mzn";
include "blackbox_libs.mzn";

% Bounds propagator: it raises the lower bound of v from the bounds of X and of
% S (the sum of X), and once X is fixed it fixes v. Both bounds of v therefore
% have the bounds of X and S as their reason.
predicate spread_BB(var int: v, array [int] of var int: X, var int: S, int: scale) =
	let {
		constraint assert(scale = 1, "spread_bb is built with scale 1");
		int: n = length(X);
		list of tuple(int, PropBnd): uses = [(i, b) | i in 1..n + 1, b in PropBnd];
	} in blackbox_bounds(
		X ++ [S, v],
		[],
		[(i, [], []) | i in 1..n + 1] ++ [(n + 2, uses, uses)],
	) ::blackbox_dll(spread_bb_lib);

predicate spread_BB_val(var int: v, array [int] of var int: X, int: scale) =
	blackbox(X ++ [scale], [], [v], []) ::blackbox_dll(spread_val_lib);

% Bounds propagator: it raises the lower bound of v from the bounds of X, and
% once X is fixed it fixes v. Both bounds of v have the bounds of X as reason.
predicate gini_BB(var int: v, array [int] of var int: X, int: scale) =
	let {
		constraint assert(scale = 10000, "gini_bb is built with scale 10000");
		int: n = length(X);
		list of tuple(int, PropBnd): uses = [(i, b) | i in 1..n, b in PropBnd];
	} in blackbox_bounds(
		X ++ [v],
		[],
		[(i, [], []) | i in 1..n] ++ [(n + 1, uses, uses)],
	) ::blackbox_dll(gini_bb_lib);

predicate gini_BB_val(var int: v, array [int] of var int: X, int: scale) =
	blackbox(X ++ [scale], [], [v], []) ::blackbox_dll(gini_val_lib);
