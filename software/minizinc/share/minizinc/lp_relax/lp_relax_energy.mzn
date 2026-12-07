/***
  Energy relaxation of a resource, for the automatic LP relaxation.

  The LP relaxation needs implied rows, not an exact linearisation. For a
  cumulative resource the implied rows are energy bounds: the Tasks that must
  run inside a window [a, c) need at most capacity * (c - a) units of energy.
  The windows come From the Tasks' static bounds (earliest start a, latest end
  c), so the rows are fixed for the whole search, as the LP's rows are.

  A row whose energies are all fixed is a constant, which the CP model's own
  propagation already enforces, so a resource with fixed Tasks, demands and
  capacity gets no row (CP-SAT's linear relaxation makes the same choice).
  Past a budget of windows, only the window spanning every task is kept.
*/

/** @group lp_relax
  The energy rows of a resource of capacity \a b for the Tasks with presence
  \a present, earliest start \a est, latest end \a lct, duration \a d and
  demand \a r.
*/
predicate lp_relax_energy(
    array[int] of var bool: present,
    array[int] of int: est,
    array[int] of int: lct,
    array[int] of var int: d,
    array[int] of var int: r,
    var int: b,
) =
    let {
        set of int: Tasks = {
            i |
            i in index_set(est)
                where (not is_fixed(present[i]) \/ fix(present[i])) /\ ub(d[i]) > 0 /\ ub(r[i]) > 0,
        };
        bool: varying = not is_fixed(b) \/ exists (i in Tasks) (
            not is_fixed(present[i]) \/ not is_fixed(d[i]) \/ not is_fixed(r[i])
        );
    } in
    if card(Tasks) == 0 \/ not varying then
        true
    else
        let {
            set of int: Starts = {est[i] | i in Tasks};
            set of int: Ends = {lct[i] | i in Tasks};
            bool: windows = card(Starts) * card(Ends) <= lp_relax_energy_windows;
            set of int: From = if windows then
                Starts
            else
                {min(Starts)}
            endif;
            set of int: To = if windows then
                Ends
            else
                {max(Ends)}
            endif;
        } in
        forall (a in From, c in To where a < c) (
            let {
                set of int: Inside = {i | i in Tasks where est[i] >= a /\ lct[i] <= c};
            } in
            if card(Inside) == 0 then
                true
            else
                sum (i in Inside) (lp_relax_task_energy(present[i], d[i], r[i])) <= b * (c - a)
            endif
        )
    endif;

/** @group lp_relax
  The most windows lp_relax_energy states per resource.
*/
int: lp_relax_energy_windows = 400;

/** @group lp_relax
  A linear lower bound on the energy of a task with presence \a p, duration
  \a d and demand \a r: exact when at most one of the three is variable.
*/
function var int: lp_relax_task_energy(var bool: p, var int: d, var int: r) =
    if is_fixed(p) /\ not fix(p) then
        0
    elseif is_fixed(d) /\ is_fixed(r) then
        fix(d) * fix(r) * bool2int(p)
    elseif is_fixed(p) /\ is_fixed(d) then
        fix(d) * r
    elseif is_fixed(p) /\ is_fixed(r) then
        fix(r) * d
    else
        max(0, lb(d)) * max(0, lb(r)) * bool2int(p)
    endif;
