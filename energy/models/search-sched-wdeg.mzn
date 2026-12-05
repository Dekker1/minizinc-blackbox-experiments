% Search: adaptive variable choice for Gecode with restarts (--restart luby).
solve :: seq_search([
    int_search(start, dom_w_deg, indomain_min),
    int_search(duration, input_order, indomain_min),
    int_search([makespan], input_order, indomain_min),
]) minimize makespan;
