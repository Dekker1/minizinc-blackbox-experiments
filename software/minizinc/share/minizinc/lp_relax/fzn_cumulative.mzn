include "lp_relax_energy.mzn";

/** @group lp_relax
  Cumulative, relaxed: the energy rows (lp_relax_energy.mzn) and, when the
  durations and demands are fixed and it is small, the linear library's
  time-indexed decomposition, a row per time point over the tasks' start
  indicators. With fixed durations and demands those rows are the classic
  time-indexed relaxation; with variable ones each term is a product that the
  linear library states with big-M rows. Past its size limit
  (nMZN__UnarySizeMax_cumul) the linear library falls back on a task
  decomposition of big-M rows. Neither kind of big-M row added bound where the
  challenge sweep met it (lp-auto/README.md), so this library states neither.
*/
predicate fzn_cumulative(
    array[int] of var int: start,
    array[int] of var int: duration,
    array[int] of var int: resource,
    var int: capacity,
) =
    let {
        set of int: Tasks = {
            i |
            i in index_set(start)
                where ub(resource[i]) > 0 /\ ub(duration[i]) > 0,
        };
        set of int: Times = dom_array([start[i] | i in Tasks]);
    } in
    lp_relax_energy(
        [true | i in index_set(start)],
        [lb(start[i]) | i in index_set(start)],
        [ub(start[i]) + ub(duration[i]) | i in index_set(start)],
        duration,
        resource,
        capacity,
    ) /\
    if card(Tasks) > 0 /\
       nMZN__UnarySizeMax_cumul >= card(Times) * card(Tasks) /\
       forall (i in Tasks) (
           is_fixed(duration[i]) /\ is_fixed(resource[i])
       ) then
        lp_relax_cumulative_time(start, duration, resource, capacity, Tasks)
    else
        true
    endif;

/** @group lp_relax
  The time-indexed decomposition of cumulative over \a tasks, as in the linear
  library's cumulative_time_decomp.
*/
predicate lp_relax_cumulative_time(
    array[int] of var int: s,
    array[int] of var int: d,
    array[int] of var int: r,
    var int: b,
    set of int: tasks,
) =
    forall (
        t in min([lb(s[i]) | i in tasks]) .. max([ub(s[i]) + ub(d[i]) | i in tasks]),
    ) (
        b >=
            sum (i in tasks) (
                if is_fixed(d[i]) then
                    bool2int(s[i] in t - fix(d[i]) + 1 .. t)
                else
                    bool2int(s[i] <= t /\ t < s[i] + d[i])
                endif *
                    r[i]
            )
    );
