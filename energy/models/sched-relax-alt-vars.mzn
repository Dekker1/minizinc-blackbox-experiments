% Redundant resource over alternative shapes, as tasks of fixed duration and
% height h or 0 (Chuffed's cumulative_vars). See relax-alt-vars.mzn.
include "sched-shape-choice.mzn";

constraint :: "Resource (shapes with height 0 or h)"
implied_constraint(
    cumulative(
        [start[shape_options[o].1] | o in ShapeOption],
        [shape_options[o].2 | o in ShapeOption],
        [shape_options[o].3 * bool2int(chosen[o]) | o in ShapeOption],
        capacity,
    ),
);
