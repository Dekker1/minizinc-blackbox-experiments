% Cumulative relaxations over alternative shapes, as tasks of usage 0 or w.
%
% Each shape option of rectangle i is a task with a fixed duration that
% starts at y[i] (over y) or x[i] (over x) and uses its width (height) when
% chosen and nothing otherwise. Chuffed posts cumulative_vars, whose
% time-tabling and TTEF use the exact area of the chosen shape and see the
% other options of the rectangle as empty. This is the Chuffed form of
% relax-alt-opt.mzn, which Chuffed would decompose.
include "shape-choice.mzn";

constraint :: "Cumulative over y (shapes with usage 0 or w)"
implied_constraint(
    cumulative(
        [y[shape_options[o].1] | o in ShapeOption],
        [shape_options[o].3 | o in ShapeOption],
        [shape_options[o].2 * bool2int(chosen[o]) | o in ShapeOption],
        strip_width,
    ),
);
constraint :: "Cumulative over x (shapes with usage 0 or h)"
implied_constraint(
    cumulative(
        [x[shape_options[o].1] | o in ShapeOption],
        [shape_options[o].2 | o in ShapeOption],
        [shape_options[o].3 * bool2int(chosen[o]) | o in ShapeOption],
        strip_height,
    ),
);
