% On q-s012-3 the optimal policy (0, 6, 8, 11) has waiting = 195441. Stock
% MiniZinc 2.11.0 prints a constant of this model with 16 digits, and Gecode
% then finds no solution (README, "PSums and MiniZinc's float printing").
% With the float printing fix in software/minizinc, it finds the optimum.
include "../models/queue-float.mzn";

constraint :: "First three switching points of the optimum"
switching[0] = 0 /\ switching[1] = 6 /\ switching[2] = 8;

constraint :: "Waiting time of the optimum"
waiting <= 195441;
