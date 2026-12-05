% One Boolean per shape option: chosen[o] holds when task i takes the shape
% of option o. Exactly one option per task is chosen.
array[ShapeOption] of var bool: chosen;

constraint :: "Shape choice"
forall (o in ShapeOption) (
    chosen[o] <-> duration[shape_options[o].1] = shape_options[o].2
);

constraint :: "One shape per task"
forall (i in Moldable) (
    sum (o in ShapeOption where shape_options[o].1 = i) (bool2int(chosen[o])) = 1
);
