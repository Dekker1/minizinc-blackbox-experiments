# Sources

Every instance comes from J. E. Beasley's OR-Library. The files are
downloaded and converted on each machine; none of the converted sets is in
git. The 11 small instances for the tests and the cross-check are converted
the same way and committed. Optima that the OR-Library files do not carry come
from the papers listed below and are kept in `instances/optima.py`.

## OR-Library (`instances/published/`)

- **Site.** <https://people.brunel.ac.uk/~mastjjb/jeb/orlib/>, data files
  under `files/`. `instances/published.py prepare` downloads them and
  checks each against the SHA-256 sum in `SHA256`, so every machine converts
  the same bytes. `prepare --from DIR` reads files downloaded earlier.
- **Licence.** MIT, as stated in `legal.html` on the site: "Copyright (c)
  (2010) (J E Beasley)".
- **Files.** `mknap1.txt`, `mknap2.txt`, `mknapcb1.txt` to `mknapcb9.txt`,
  `mkcbres.txt`, `gap1.txt` to `gap12.txt` and `gapa.txt` to `gapd.txt`
  (28 files).

| Set | File | Size | Count | Sense | Reference values |
| --- | --- | --- | ---: | --- | --- |
| `mknap1` | `mknap1.txt` | 6 to 50 items, 5 to 10 rows | 7 | max | optima in the file |
| `mknap2` | `mknap2.txt` | 20 to 105 items, 2 to 30 rows | 48 | max | optima in the file |
| `cb1` to `cb9` | `mknapcb1.txt` to `mknapcb9.txt` | 100, 250, 500 items; 5, 10, 30 rows | 270 | max | `mkcbres.txt`; proved optima for `cb1` and `cb4` |
| `gap1` to `gap12` | `gap1.txt` to `gap12.txt` | 5 to 10 agents, 15 to 60 jobs | 60 | max | optima in `gapinfo.html` |
| `gapa` to `gapd` | `gapa.txt` to `gapd.txt` | 5 to 20 agents, 100 or 200 jobs | 24 | min | `optima.py` |

Papers behind the sets:

- `mknap1`: C. C. Petersen, "Computational experience with variants of the
  Balas algorithm applied to the selection of R&D projects", Management
  Science 13 (1967). `mknap2` collects the sento, weing, weish, pb and hp
  problems from the literature cited in `mknapinfo.html`.
- `mknapcb1` to `mknapcb9`: P. C. Chu and J. E. Beasley, "A genetic
  algorithm for the multidimensional knapsack problem", Journal of
  Heuristics 4 (1998). Problems 1 to 10 of each file have tightness ratio
  0.25, 11 to 20 have 0.5 and 21 to 30 have 0.75. `mkcbres.txt` gives the
  LP optimum and the best value of the genetic algorithm for each.
- `gap1` to `gap12`: I. H. Osman, "Heuristics for the generalised
  assignment problem: simulated annealing and tabu search approaches", OR
  Spektrum 17 (1995), and D. G. Cattrysse,
  M. Salomon and L. N. Van Wassenhove, "A set partitioning heuristic for
  the generalized assignment problem", EJOR 72 (1994). The files state the
  problems as maximisation.
- `gapa` to `gapd`: P. C. Chu and J. E. Beasley, "A genetic algorithm for
  the generalised assignment problem", Computers & Operations Research 24
  (1997). Minimisation, in file order 5x100, 5x200, 10x100, 10x200,
  20x100 and 20x200 (agents by jobs).

### Conversion

The names are the set followed by the problem number: `cb1-01` is problem
00 of `mknapcb1.txt` (`5.100-00` in `mkcbres.txt`) and `gap4-1` is the
first problem of `gap4.txt`. Problem 2 of `mknap1` has profits with one
decimal place, so its profits and optimum are scaled by 10. Each `.dzn`
carries `known_optimum` (0 when no proved optimum is known), `best_known`
and the root LP duals for the root cut of the plain models.

The duals are kept in `instances/root_duals.csv`, which is in git, since
HiGHS need not return the same optimal duals on every platform.
`published.py duals` recomputes them with the pinned HiGHS, checks the LP
optimum of every Chu and Beasley instance against `mkcbres.txt` (relative
difference below 10⁻³) and rewrites the file. Any duals of the right sign
give a valid cut; the duals only decide its strength.

## Optima beyond the OR-Library files (`instances/optima.py`)

- **`cb1` (5.100) and `cb4` (10.100).** Proved optimal with CPLEX, as
  stated by J. Puchinger, G. R. Raidl and U. Pferschy, "The
  multidimensional knapsack problem: structure and algorithms", TU Wien
  report (2007), <https://www.ac.tuwien.ac.at/files/pub/puchinger-07.pdf>,
  and in arXiv:1708.07069. The values equal the genetic algorithm's in
  `mkcbres.txt` and the table of
  <https://github.com/boussier/mkp-optimal-solutions> (`optimal_values.csv`).
  Apart from the class-level statements, we saw these values only in that
  repository, which is not peer reviewed; the runs check them.
- **`cb7` (30.100).** Kept as best known values only (`MKP_BEST`). The same
  repository lists them as proved by R. Mansini and M. G. Speranza's
  CORAL ("CORAL: an exact algorithm for the multidimensional knapsack
  problem", INFORMS Journal on Computing 24, 2012); six exceed the genetic
  algorithm's values. We could not read CORAL's own table.
- **`gapa` to `gapd`.** M. Yagiura, T. Ibaraki and F. Glover, "A path
  relinking approach with ejection chains for the generalized assignment
  problem", EJOR 169 (2006), Table 6 ("known to be optimal"); M. Posta,
  J. A. Ferland and P. Michelon, CIRRELT-2011-17,
  <https://www.cirrelt.ca/DocumentsTravail/CIRRELT-2011-17.pdf>, Tables 1
  and 2 (sets C and D); T. Maehara and K. Murota, METR 2013-31,
  <https://www.keisu.t.u-tokyo.ac.jp/data/2013/METR13-31.pdf>, Table 5.5
  (set A). Yagiura's page,
  <https://www-or.amp.i.kyoto-u.ac.jp/~yagiura/gap/>, lists the same
  values. `gapd-6` (d20200) is open: 12241 is the best known value of
  Yagiura et al. (Posta et al. report 12244 and the lower bound 12235).

With these, 198 of the 409 instances have a proved optimum.

## The small instances (`instances/small/`)

`mknap1-01` to `mknap1-05`, `weing1` and `pb5` (from `mknap2`), `gap1-1`,
`gap1-3`, `gap1-5` and `gap5-2`, the same set the prototype's cross-check
used. `published.py small` writes them; `published.py small --check`
converts them again and compares the result with the committed files. The tests also
solve each one as a MIP with HiGHS (`lpsolve.py`) and compare with the
published optimum.
