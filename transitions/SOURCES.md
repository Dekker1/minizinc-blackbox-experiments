# Instance sources

The two benchmark sets come from one repository, and the third family is
generated. `make_instances.py` reads the raw files as JSON only.

## Arigliano et al. 2018b, 73 time zones (`ari18r`, `ari18x`)

A. Arigliano, G. Ghiani, A. Grieco, E. Guerriero and I. Plana.
"Time-dependent asymmetric traveling salesman problem with time windows:
properties and an exact algorithm". *Discrete Applied Mathematics*
261:28–39, 2019. DOI
[10.1016/j.dam.2018.09.017](https://doi.org/10.1016/j.dam.2018.09.017).

- Files: `instances/raw/ari18/`, copied from
  <https://github.com/gleraromero/tdtsptw>, directory
  `instances/guerriero_et_al_2014b`, commit
  `9c3856cfa5b98a58a10430f3e8c9be13bbb1c186`. Twelve of its instances: the
  eleven in the suite and `15_70_A_100_A1`, which only the tests use.
- Licence: MIT, for the repository (`instances/raw/LICENSE-tdtsptw`). The
  original authors state no licence for the instances.
- Reference makespans (`instances/references.csv`): the column "Arigliano et
  al" of `tdtsptw-optima.ods` in the same repository. They are optimal for
  every instance with n ≤ 30, from G. Lera-Romero, J. J. Miranda-Bront and
  F. J. Soulignac, "Dynamic programming for the time-dependent traveling
  salesman problem with time windows", *INFORMS Journal on Computing*
  34(6):3292–3308, 2022, DOI
  [10.1287/ijoc.2022.1236](https://doi.org/10.1287/ijoc.2022.1236).
- The same instances in their original text format are in
  <https://github.com/romainfontaine/tdtsptw-ejor23>
  (`benchmarks/Ari18Vu20.tar.gz`, MIT). The study used them to check that
  the JSON is read correctly. They are not needed here.

## Arigliano et al. 2015, 3 time zones (`ari15`)

A. Arigliano, G. Ghiani, A. Grieco and E. Guerriero. "Time dependent
traveling salesman problem with time windows: properties and an exact
algorithm". Technical report, 2015. These instances are also the core set
of Montero, Méndez-Díaz and Miranda-Bront (*Computers & Operations Research*
88:280–289, 2017, DOI
[10.1016/j.cor.2017.06.026](https://doi.org/10.1016/j.cor.2017.06.026))
and of Vu, Hewitt, Boland and Savelsbergh (*Transportation Science* 54(3),
2020, DOI [10.1287/trsc.2019.0911](https://doi.org/10.1287/trsc.2019.0911)).

- Files: `instances/raw/ari15/`, from the same repository and commit,
  directory `instances/guerriero_et_al_2014`. Two suite instances and
  `15_70_A_A1` for the tests.
- Licence: MIT, for the repository.
- Reference makespans: the `MAKESPAN` tag of that directory's
  `solutions.json`.

## Synthetic sine family (`sine`)

`make_instances.py` generates this family (`generate_sine`) with the random
stream of the showcase prototype: every arc's transition time is the ceiling
of a
constant plus two sine terms of the departure time, which is FIFO by
construction. The seed, the number of customers and the horizon are in the
instance name. The values are computed in double precision, so a machine
whose libm rounds differently could get different instances;
`instances/MANIFEST.sha256` catches that.

## Travel-time model

Both Arigliano sets use the IGP model of S. Ichoua, M. Gendreau and J.-Y. Potvin,
"Vehicle dispatching with time-dependent travel times", *European Journal of
Operational Research* 144(2):379–396, 2003, DOI
[10.1016/S0377-2217(02)00147-9](https://doi.org/10.1016/S0377-2217(02)00147-9).
Each arc class has a constant speed in each time zone, so the arrival time is
a continuous, increasing and piecewise-linear function of the departure time.

## Conversion to integers

- Time is scaled by an integer factor S: S = 1 is minutes, S = 10 tenths of
  a minute and S = 100 hundredths. Distances and zone boundaries are
  multiplied by S and kept as exact rationals. The integer arrival function
  is the ceiling of the exact one, which is again nondecreasing.
- The 2018b speeds have denominators up to 250,000. Exact segment
  coefficients then overflow the 32-bit integers that Chuffed and the
  blackbox interface need, so `ari18r` rounds every speed to the nearest
  0.01 first. Its optima are therefore close to, not equal to, the
  published ones: `15_70_A_50_A1` at S = 10 has optimum 4342 against the
  published 434.81. `ari18x` keeps the exact speeds for the one test
  instance where the coefficients fit in 32 bits, and its optimum (599)
  equals `ari18r`'s. Compare `ari18r` optima within this experiment only,
  never digit for digit with the literature.
- `ari15` needs no rounding. Its optima approach the published makespan
  times S as S grows: `40_70_A_A1` gives 1708, 17070 and 170674 at S = 1,
  10 and 100, against 1706.74.
- Customer windows are rounded inwards to integers. The vehicle leaves the
  depot at its ready time, since, under FIFO, waiting at the depot cannot
  shorten the makespan. The objective is the return time to the depot.
- Customers are renumbered by window start. `meta.order` in each instance's
  JSON maps them back.

## Considered and not used

These are the study's reasons, unchanged:

- Cordeau, Ghiani and Guerriero (2014) and Adamo et al. (2020): TD-TSP without
  time windows, too weak for a CP tree search without a strong bound.
- Vu et al. (2020) with n ≥ 59: too large.
- IGP versions of the classic TSPTW sets: no time-dependent optima to check
  against.
- The Lyon data of Melgarejo, Laborie and Solnon (CPAIOR 2015, DOI
  [10.1007/978-3-319-18008-3_1](https://doi.org/10.1007/978-3-319-18008-3_1)):
  step functions, and the download page refuses automated clients.
- Barrault, Pralet, Picard and Sawyer (CP 2026, DOI
  [10.4230/LIPIcs.CP.2026.3](https://doi.org/10.4230/LIPIcs.CP.2026.3)): their
  satellite instances have not been released.
