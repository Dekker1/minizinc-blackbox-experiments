% Search: choose all shapes first, then place rectangles bottom-up.
%
% Rectangles come in decreasing area order (the instances list them so),
% each with its widest shape first. After the shapes are fixed, every
% cumulative knows the exact areas.
solve :: seq_search([
    int_search(width, input_order, indomain_max),
    int_search(y, smallest, indomain_min),
    int_search(x, smallest, indomain_min),
]) minimize strip_height;
