% Search: adaptive variable choice for Gecode with restarts.
%
% Positions by domain over weighted degree, lowest value first, then the
% widths. Run with --restart luby: the weights carry over restarts.
solve :: seq_search([
    int_search(y ++ x, dom_w_deg, indomain_min),
    int_search(width, input_order, indomain_min),
]) minimize strip_height;
