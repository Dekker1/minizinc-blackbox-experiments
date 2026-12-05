% Pure baseline in the style of Simonis and O'Sullivan (CP 2008): diffn
% (Gecode: nooverlap) with cumulative along both axes (in the base model),
% and interval branching on x first, then on y. Each coordinate gets an
% interval variable, the coordinate divided by an interval width
% proportional to the square's size. Search fixes the x interval of every
% square, largest first, then x itself, then the y intervals and y.
include "packing.mzn";

% The interval width as a percentage of the square's size.
int: interval_percent = 30;

function int: interval_width(Square: i) = max(1, (interval_percent * size[i] + 99) div 100);

array[Square] of var int: x_interval = [x[i] div interval_width(i) | i in Square];
array[Square] of var int: y_interval = [y[i] div interval_width(i) | i in Square];

% The model's search; search-*.mzn turns it into a solve item.
array[int] of ann: model_search = [
    int_search(x_interval, input_order, indomain_min),
    int_search(x, input_order, indomain_min),
    int_search(y_interval, input_order, indomain_min),
    int_search(y, input_order, indomain_min),
];
