#!/usr/bin/env python3
"""Blackbox for the interface smoke test.

Mode is given as argv[1] so one script covers every propagator shape:

  relational  value, predicate  -> 1 iff sum(xs) is even
  functional  value, function   -> [sum(xs), max(xs)]
  bounds      bounds propagator -> input is lb0,ub0,lb1,ub1,...; tighten each
                                   x_i to [lb_i, ub_i] intersected with the box
                                   implied by sum(x) <= LIMIT (argv[2])

Every call is logged to stderr so the tests can count evaluations.
"""

import sys


def parse(seg, conv):
    return [conv(t) for t in seg.split(",") if t.strip()]


def main():
    mode = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    calls = 0

    for line in sys.stdin:
        int_seg, _, float_seg = line.partition(";")
        xs = parse(int_seg, int)
        calls += 1

        if mode == "relational":
            out = [1 if sum(xs) % 2 == 0 else 0]
        elif mode == "functional":
            out = [sum(xs), max(xs)]
        elif mode == "bounds":
            lbs, ubs = xs[0::2], xs[1::2]
            # sum(x) <= limit  =>  x_i <= limit - sum of the other lower bounds
            total_lb = sum(lbs)
            out = []
            for i, (lb, ub) in enumerate(zip(lbs, ubs)):
                out += [lb, min(ub, limit - (total_lb - lbs[i]))]
        else:
            raise SystemExit(f"unknown mode {mode}")

        print(",".join(map(str, out)) + ";", flush=True)
        print(f"call {calls}: {xs} -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
