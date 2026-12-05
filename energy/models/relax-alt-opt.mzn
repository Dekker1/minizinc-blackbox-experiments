% Cumulative relaxations over alternative shapes, as optional tasks.
%
% Each shape option of rectangle i is an optional task with a fixed duration
% and a fixed usage, present exactly when it is chosen, starting at y[i]
% (over y) or x[i] (over x). With fixed sizes, the solver's own cumulative
% reasoning uses the exact area of a chosen shape, and it can rule out an
% option that does not fit. Gecode posts its native optional cumulative
% (time-tabling, edge finding, and optional tasks). Chuffed has no optional
% cumulative and would decompose this; relax-alt-vars.mzn is its version.
include "shape-choice.mzn";

constraint :: "Cumulative over y (optional shapes)"
implied_constraint(
    cumulative(
        [if chosen[o] then y[shape_options[o].1] else <> endif | o in ShapeOption],
        [shape_options[o].3 | o in ShapeOption],
        [shape_options[o].2 | o in ShapeOption],
        strip_width,
    ),
);
constraint :: "Cumulative over x (optional shapes)"
implied_constraint(
    cumulative(
        [if chosen[o] then x[shape_options[o].1] else <> endif | o in ShapeOption],
        [shape_options[o].2 | o in ShapeOption],
        [shape_options[o].3 | o in ShapeOption],
        strip_height,
    ),
);
