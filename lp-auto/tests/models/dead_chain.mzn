% Linking case (routing-flexible, hrc): a chain of dead definitions. b[2] is
% unused, and b[1] is used only in the definition of b[2]. The plain
% compilation removes b[2] with its definition, and then b[1] with its own,
% so linking b[1] would keep its definition in the CP model. Both must be
% skipped.
var 0 .. 10: x;
var 0 .. 10: y;
array[1 .. 2] of var bool: b;

constraint :: "Inner"
b[1] = (x <= 5);
constraint :: "Outer, unused"
b[2] = (b[1] \/ y >= 8);
constraint :: "Demand"
x + y >= 7;

solve minimize x + 2 * y;

output ["x = \(x);\ny = \(y);\n"];
