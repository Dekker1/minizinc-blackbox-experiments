#!/usr/bin/env python3
"""Toy expensive objective: -sum((x_i - t_i)^2) with t_i = i mod 7.

Stands in for a simulator. Counts calls on stderr so we can compare how many
evaluations each search strategy needs.
"""

import sys

calls = 0
for line in sys.stdin:
    xs = [int(t) for t in line.partition(";")[0].split(",") if t.strip()]
    calls += 1
    obj = -sum((x - (i % 7)) ** 2 for i, x in enumerate(xs, start=1))
    print(f"{obj};", flush=True)
    print(f"calls={calls} obj={obj}", file=sys.stderr)
