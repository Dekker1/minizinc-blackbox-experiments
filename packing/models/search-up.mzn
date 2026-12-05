% Bottom-up: fix side to its smallest remaining value first, then run the
% model's search, so the first packing found is optimal and every smaller
% side is refuted by a complete search. This is how the optimal packing
% solvers of Korf, Simonis and O'Sullivan, and Huang and Korf proceed
% (candidate enclosures in increasing size).
solve :: seq_search([int_search([side], input_order, indomain_min)] ++ model_search) minimize side;
