% Prints, at flattening time, the scaled value of every policy and the table
% rows of queue-table.mzn, for tests/test_queueing.py.

include "../models/queue-table.mzn";

% (wq, b) of every policy, in the enumeration order of the table.
array[int] of int: all_values = [
    x
  | p in 0 .. n_policies - 1,
    x in let {
        tuple(int, int): v = value_of([policies[p * workers + i + 1] | i in Point]);
    } in
    [v.1, v.2]
];

constraint :: "Dump policies and table"
trace_stdout("POLICIES \(policies)\nVALUES \(all_values)\nROWS \(rows)\n", true);
