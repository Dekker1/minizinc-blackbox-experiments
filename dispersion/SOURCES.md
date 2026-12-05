# Sources

The benchmark is the published instance set of Iosif, Ploskas, Stergiou and
Tsouros. It is downloaded at a pinned commit and converted on each machine;
none of it is in git. The 12 small instances for the cross-check are
generated and committed.

## The published benchmark (`instances/published/`)

- **Repository.** <https://github.com/pkiosif/Modeling-pDDs>, directory
  `Benchmarks/`, at commit `1b1cd7af15d86677c608d20b8ae4d24dc62f3bc9`
  (`COMMIT` in `instances/published.py`).
- **Licence.** MIT (`LICENSE.txt` at that commit, copyright 2026 Panteleimon
  Iosif).
- **Papers.** The instances of P. Iosif, N. Ploskas, K. Stergiou and
  D. Tsouros, "Modeling the p-Dispersion Problem with Distance Constraints",
  ModRef 2025 and CP 2026 (LIPIcs, DOI
  [10.4230/LIPIcs.CP.2026.30](https://doi.org/10.4230/LIPIcs.CP.2026.30)).
  The grid classes with 30 and 80 sites are those of N. Ploskas, K. Stergiou
  and D. Tsouros, "The p-Dispersion Problem with Distance Constraints",
  CP 2023 (DOI [10.4230/LIPIcs.CP.2023.30](https://doi.org/10.4230/LIPIcs.CP.2023.30)).
- **Classes.** 21 classes of ten instances each. The MDPLIB-based classes
  take their distances from GKD d1 (Euclidean, 100 to 1000 sites), MDG-a1
  and MDG-b (uniform, 100 to 2000 sites). The grid classes place 30 to 1000
  sites on grids of side 10 to 60. The BINS classes draw 500 to 2000 sites
  from about 4000 waste-bin locations in Kozani, with distances in metres.
  Requirements are drawn up to an eighth of the largest distance (the
  `_div8` classes). `published.py list` prints every class with its label in
  the papers.

### File format and conversion

A file holds "n p", then the n(n − 1)/2 distances as "i j d" in
upper-triangle order, then the p(p − 1)/2 requirements as "a b r" with
0-based positions, meaning distance > r. In the MDPLIB and BINS classes, d
and r are reals. The grid files number sites by grid node; the authors'
readers ignore the site columns and use the row order, as does the
importer.

The importer converts as the authors' readers do. With k decimals, a value
x becomes int(float(x) · 10^k), truncated towards zero. Their OR-Tools and
CP Optimizer readers use k = 0, while their Choco reader takes k as an
argument and uses the same double arithmetic. Their published experiments
use k = 0: "we have decided to only retain the integer part of these
distances" (CP 2026, Section 3.4). A strict requirement r is stored
inclusively, as r + 1. The output per instance is `<stem>.dzn`, `.dist`
(the binary distance matrix), `.json` (the requirement matrix and the
checksum) and `.bb.dzn` (the absolute path to the `.dist` file) in
`published/k<k>/`, with the stem `<class>-i<number>-k<k>`. The instance
number is the authors' file number: 0 to 9 for the grid and BINS classes
and 1 to 10 (`new1` to `new10`) for the MDPLIB classes.

### What the run uses

The first two instances of each class below, at k = 0, plus k = 1 and 2
on the first five classes, whose distances are real-valued:

| Classes | Sites | p | k |
| --- | --- | --- | --- |
| BINS | 500, 2000 | 50, 100 | 0, 1, 2 |
| MDG-b15, MDG-b40 | 500, 2000 | 50, 100 | 0, 1, 2 |
| GKD d1 | 500 | 50 | 0, 1, 2 |
| grid | 150 to 1000 | 50 to 150 | 0 |
| BINS | 500, 1000 | 70, 50 | 0 |
| GKD d1 | 1000 | 100 | 0 |

The classes with 100 sites or fewer are left out because the earlier
p-dispersion project and the ModRef 2026 paper already cover them.

## The small instances (`instances/small/`)

`instances/generate.py` writes 12 instances: 12, 16 and 20 sites with 4,
5 and 6 positions, seeds 1 and 2, in two classes modelled on the MDPLIB
ones. `euclid` places distinct integer points in [0, 1000]² and rounds the
Euclidean distance; `uniform` draws symmetric distances uniformly from 0 to
1000. Requirements follow the published classes: a strict r drawn uniformly
from 0 to max_distance div 8 and stored inclusively as r + 1. Each instance
has its own random generator, seeded from its class, size and seed.
`generate.py --check` regenerates them and compares the result with the
committed files. `brute.py` finds their optima.
