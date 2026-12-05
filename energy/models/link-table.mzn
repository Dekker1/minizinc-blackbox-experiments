% Area link: the shape of each rectangle is one of its divisor pairs, from a
% table. The table is small (one row per divisor that fits the strip) and
% gives domain consistency between width and height.

% The (width, height) pairs with the right area that fit the strip.
function array[int, 1 .. 2] of int: shape_table(Rect: i) =
    array2d(
        1 .. card(shape_widths(i)),
        1 .. 2,
        [
            v
          | w in shape_widths(i),
            v in [w, area[i] div w]
        ],
    );

constraint :: "Area (table)"
forall (i in Rect) (
    table([width[i], height[i]], shape_table(i))
);
