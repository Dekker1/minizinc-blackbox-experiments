% Search: choose every shape first (shortest duration first), then schedule
% tasks by earliest start.
solve :: seq_search([
    int_search(duration, input_order, indomain_min),
    int_search(start, smallest, indomain_min),
    int_search([makespan], input_order, indomain_min),
]) minimize makespan;
