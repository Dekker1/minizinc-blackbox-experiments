include "fzn_cumulative_opt_decomp.mzn";
include "lp_relax_energy.mzn";

/** @group lp_relax
  Cumulative over optional tasks, relaxed: the energy rows, with each task's
  energy counted when it occurs (lp_relax_energy.mzn), and, when the durations
  and demands are fixed and it is small, the standard library's time-indexed
  decomposition; never its task decomposition (see fzn_cumulative.mzn).
*/
predicate fzn_cumulative_opt(
    array[int] of var opt int: start,
    array[int] of var int: duration,
    array[int] of var int: resource,
    var int: capacity,
) =
    let {
        set of int: Tasks = {
            i |
            i in index_set(start)
                where ub(occurs(start[i])) > 0 /\
                ub(resource[i]) > 0 /\
                ub(duration[i]) > 0,
        };
        int: horizon = if card(Tasks) == 0 then
            0
        else
            max([ub(start[i]) + ub(duration[i]) | i in Tasks]) - min([lb(start[i]) | i in Tasks]) + 1
        endif;
    } in
    lp_relax_energy(
        [occurs(start[i]) | i in index_set(start)],
        [lb(start[i]) | i in index_set(start)],
        [ub(start[i]) + ub(duration[i]) | i in index_set(start)],
        duration,
        resource,
        capacity,
    ) /\
    if card(Tasks) > 0 /\
       nMZN__UnarySizeMax_cumul >= horizon * card(Tasks) /\
       forall (i in Tasks) (
           is_fixed(duration[i]) /\ is_fixed(resource[i])
       ) then
        fzn_cumulative_opt_time(start, duration, resource, capacity)
    else
        true
    endif;
