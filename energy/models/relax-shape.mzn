% Cumulative relaxations over the shape variables.
%
% Every horizontal line crosses rectangles of total width at most the strip
% width, and every vertical line crosses at most strip_height of height.
% Usage and duration are both variables, so Gecode posts its cumulatives
% propagator and Chuffed cumulative_vars; both see the energy of a rectangle
% as lb(width) * lb(height) until its shape is fixed.
constraint :: "Cumulative over y (shape variables)"
implied_constraint(cumulative(y, height, width, strip_width));
constraint :: "Cumulative over x (shape variables)"
implied_constraint(cumulative(x, width, height, strip_height));
