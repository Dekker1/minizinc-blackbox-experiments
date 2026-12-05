% Pure baseline in the style of Simonis and O'Sullivan (CP 2011): diffn
% (Gecode: nooverlap) with cumulative along both axes (in the base model),
% and dichotomic (bisection) branching on x first, then on y, largest
% square first.
include "packing.mzn";

% The model's search; search-*.mzn turns it into a solve item.
array[int] of ann: model_search = [
    int_search(x, input_order, indomain_split),
    int_search(y, input_order, indomain_split),
];
