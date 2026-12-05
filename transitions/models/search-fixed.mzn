% Fixed search: build the tour (customers are numbered by release, so
% indomain_min prefers early customers), then time everything as early as
% propagation allows. With FIFO arrivals the earliest schedule of a tour is
% optimal for it. Chuffed's free search (-f) alternates with this one.
solve :: seq_search([
    int_search(succ, first_fail, indomain_min),
    int_search([depart], input_order, indomain_min),
    int_search(start, input_order, indomain_min),
    int_search([objective], input_order, indomain_min),
]) minimize objective;
