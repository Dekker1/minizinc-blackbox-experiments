% Search: schedule tasks by earliest start, shapes last.
solve :: seq_search([
    int_search(start, smallest, indomain_min),
    int_search(duration, input_order, indomain_min),
    int_search([makespan], input_order, indomain_min),
]) minimize makespan;
