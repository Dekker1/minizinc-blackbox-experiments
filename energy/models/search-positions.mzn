% Search: place rectangles bottom-up, shapes last.
%
% Branch on y (smallest lower bound first, lowest value), then x, then the
% width. Shapes stay open while the positions are decided, which is where
% the area of a rectangle and lb(width) * lb(height) differ.
solve :: seq_search([
    int_search(y, smallest, indomain_min),
    int_search(x, smallest, indomain_min),
    int_search(width, input_order, indomain_min),
]) minimize strip_height;
