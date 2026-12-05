% One Boolean per shape option: chosen[o] holds when rectangle i takes the
% shape (w, h) of option o. Exactly one option per rectangle is chosen.
array[ShapeOption] of var bool: chosen;

constraint :: "Shape choice"
forall (o in ShapeOption) (
    chosen[o] <-> width[shape_options[o].1] = shape_options[o].2
);

constraint :: "One shape per rectangle"
forall (i in Rect) (
    sum (o in ShapeOption where shape_options[o].1 = i) (bool2int(chosen[o])) = 1
);
