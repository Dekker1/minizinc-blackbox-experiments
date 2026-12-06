# Sources

The problem and instance generator come from D. Terekhov and
J. C. Beck, "A Constraint Programming Approach for Solving a Queueing
Control Problem", Journal of Artificial Intelligence Research 32 (2008),
123–167. The problem itself is P1 of O. Berman, J. Wang and K. P. Sapna,
"Optimal Management of Cross-Trained Workers in Services with Negligible
Switching Costs", European Journal of Operational Research 167(2) (2005),
349–369. Terekhov and Beck's 300 instances were never published, so every
instance here is redrawn with their generator. Nothing is downloaded.

## The generator (`instances/generate.py`)

Section 6.1 of Terekhov and Beck describes the generator. For each capacity S in
{10, 20, ..., 100} it draws

- the number of workers N uniformly from {2, ..., 38};
- the arrival rate λ from {5, ..., 99};
- the service rate μ from {1, ..., 49};
- the required back-room staffing Bl from {1, ..., 4};

and keeps the draw if three conditions hold. The largest policy
(S − N, ..., S − 1) meets B ≥ Bl, so the instance is feasible. The smallest
policy (0, ..., N − 1) does not, since it would then be optimal. The largest
policy is not optimal, which holds exactly when the next-largest policy
(S − N − 1, S − N + 1, ..., S − 1) meets B ≥ Bl.

`generate.py` follows these rules and adds three requirements: N ≤ S − 1
(a policy must fit), Bl < N and a scaled waiting time below 2^31 so that
the integer models do not overflow. Each instance draws from its own random
number generator, `random.Random(f"{S}-{index}")`, so an instance does not
depend on which others are drawn. Instances are written with scale 10^6.
The models minimise ceil(10^6 Wq) and require floor(10^6 B) ≥ 10^6 Bl.

## The paper-sized set (`instances/paper/`, not in git)

This set has S in {10, 20, ..., 100} with indices 1 to 30, giving 300
instances, the size of the paper's set. `generate.py prepare` writes them.
The committed manifest `instances/paper.csv` lists each instance's
parameters and policy count, and `generate.py --check` compares a fresh
draw against it. The instances
with indices 1 and 2 are the 20 instances of the prototype
(`blackbox-showcases/09-queueing-control/instances/`) and regenerate byte
for byte.

## The small instances (`instances/small/`)

This set has S in {6, 8, 10, 12} with indices 1 to 3, giving 12 instances
with N capped at S − 1 and at most 924 policies each. They are committed.
`brute.py` finds their optima by enumeration, and `crosscheck.py` compares
every configuration against those optima.
