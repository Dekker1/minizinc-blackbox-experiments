% Redundant resource over alternative shapes, as optional tasks with fixed
% duration and height, present when chosen (Gecode's native optional
% cumulative). See relax-alt-opt.mzn.
include "sched-shape-choice.mzn";

constraint :: "Resource (optional shapes)"
implied_constraint(
    cumulative(
        [if chosen[o] then start[shape_options[o].1] else <> endif | o in ShapeOption],
        [shape_options[o].2 | o in ShapeOption],
        [shape_options[o].3 | o in ShapeOption],
        capacity,
    ),
);
