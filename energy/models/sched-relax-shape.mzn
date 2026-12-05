% The resource, as a cumulative over the shape variables. Gecode posts its
% cumulatives propagator and Chuffed cumulative_vars; both count a task as
% lb(duration) * lb(height) until its shape is fixed.
constraint :: "Resource (shape variables)"
cumulative(
    [start[i] | i in Moldable],
    [duration[i] | i in Moldable],
    [height[i] | i in Moldable],
    capacity,
);
