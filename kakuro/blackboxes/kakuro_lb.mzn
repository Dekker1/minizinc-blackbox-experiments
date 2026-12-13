% The Kakuro bounds propagator, written in MiniZinc and run through the MiniZinc
% evaluator (software/mzn-eval). CMake compiles this file into libkakuro_bb.
%
% main receives the bounds of the propagator's variables as (lb, ub) pairs,
% in the order x_1, ..., x_n, s, and returns the new bounds in the same layout.
% s is a constant, so its pair is (s, s).

% New upper bounds for the variables of a Kakuro word with lower bounds lbx and
% sum s. The variables take distinct digits, so after sorting, each lower bound
% must be at least one more than the one before it. kub_rec computes how much
% each sorted lower bound must rise for that (the excess). If the adjusted lower
% bounds exceed s, every upper bound is set below its lower bound (failure).
function array[int] of int: kakuro_prop_ub(array[int] of int: lbx, int: s) =
	let {
		int: l = length(lbx);
		int: sumlb = sum(lbx);
		array[1..l] of int: slbx = sort(lbx);
		array[1..l] of int: excessa = kub_rec(slbx, 1, l, slbx[1] - 1, [0 | i in 1..l]);
		int: adjlb = sumlb + sum(excessa);
		int: slack = s - adjlb;
		array[1..l] of int: albs = [slbx[i] + excessa[i] | i in 1..l];
		array[1..l] of int: mlbs = [
			let {
				1..l: r = max(k in j..l)(forall(m in j + 1..k)(excessa[m] > 0) * k);
			} in albs[r]
		| j in 1..l];
		array[1..l] of int: fub = [
			if slack >= 0 then
				let {
					int: mb = max(j in 1..l where slbx[j] = lbx[i])(mlbs[j]);
				} in slack + mb
			else
				lbx[i] - 1
			endif
		| i in 1..l];
	} in fub;

function array[int] of int: kub_rec(
	array[int] of int: slb,
	int: i,
	int: l,
	int: prev,
	array[int] of int: ex,
) =
	if i > l then
		ex
	else
		let {
			int: excess = if prev < slb[i] then 0 else prev + 1 - slb[i] endif;
			array[1..l] of int: newex = [if j = i then excess else ex[j] endif | j in 1..l];
			int: newprev = if prev < slb[i] then slb[i] else prev + 1 endif;
		} in kub_rec(slb, i + 1, l, newprev, newex)
	endif;

% New lower bounds, by the same reasoning on the dual digits y_i = 10 - x_i:
% upper-bound propagation on y is lower-bound propagation on x.
function array[int] of int: kakuro_prop_lb(array[int] of int: ubx, int: s) =
	let {
		array[int] of int: lby = [10 - ubx[i] | i in index_set(ubx)];
		array[int] of int: rawyub = kakuro_prop_ub(lby, 10 * length(ubx) - s);
		% y are Kakuro digits too, so their upper bounds cannot exceed 9.
		array[int] of int: yub = [min(9, rawyub[i]) | i in index_set(rawyub)];
	} in [10 - yub[i] | i in index_set(yub)];

function tuple(array[int] of int, array[int] of float): main(
	array[int] of int: x,
	array[int] of float: y,
) =
	let {
		array[int] of int: lbs = [x[i] | i in 1..length(x) - 2 where i mod 2 = 1];
		array[int] of int: ubs = [x[i] | i in 1..length(x) - 2 where i mod 2 = 0];
		int: s = x[length(x)];
		array[int] of int: raw_fub = kakuro_prop_ub(lbs, s);
		array[int] of int: fub = [min(ubs[i], raw_fub[i]) | i in index_set(ubs)];
		array[int] of int: flb = kakuro_prop_lb(fub, s);
	} in (
		[if j == 1 then flb[i] else fub[i] endif | i in index_set(flb), j in 1..2]
		++ [x[length(x)], x[length(x)]],
		[],
	);
