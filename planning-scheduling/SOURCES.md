# Sources

Every instance comes from John Hooker's planning and scheduling archive. The
archive states no licence, so neither it nor anything converted from it is
in git. Each machine downloads it, checks its SHA-256 checksum and converts
it (`instances/hooker.py prepare`). The tests and the cross-check use the
same converted files, so they need the download too.

## Hooker's planning and scheduling instances (`instances/published/`)

- **Page.** <https://johnhooker.tepper.cmu.edu/instances.htm>, "Planning and
  Scheduling Problem Instances". It links to the archive at
  <http://public.tepper.cmu.edu/jnh/planningandscheduling.zip>, which now
  redirects to <https://johnhooker.tepper.cmu.edu/planningandscheduling.zip>.
  `hooker.py` downloads from the second address.
- **SHA-256.** `13988f37f7d272629099ef27c6771f0a7af3cd606952d5e1631f206db13f8bf7`
  (`SHA256` in `instances/hooker.py`). `prepare` checks it before reading
  anything, and `prepare --from FILE` reads a copy downloaded earlier.
- **Licence.** None stated. The page offers the files without terms. That
  is why the archive and the converted instances stay out of git.
- **Papers.** The page cites J. N. Hooker, "A hybrid method for planning and
  scheduling", CP 2004; "Planning and scheduling to minimize tardiness",
  CP 2005; and a working paper that became "Planning and scheduling by
  logic-based Benders decomposition", Operations Research 55(3), 2007.
- **Contents.** 336 OPL data files. `df14j3m50.dat` holds the generator's
  parameters, not an instance, and is skipped. The other 335 become
  `published/hooker/<name>.dzn`. The archive is read as data; nothing in it
  is executed.

### Classes

The names are `<class><jobs>j<facilities>m<k>`, with k from 1 to 5. Every
facility has capacity 10 and every demand is drawn from 1 to 10. From the
page's description of the generator:

| Class | Windows | Facilities | Jobs | Facility speeds |
| --- | --- | ---: | --- | --- |
| `c` | every job released at 0, one common deadline | 2 to 4 | 10 to 38 | differ by up to a factor of M |
| `e` | every job released at 0, deadline 33 | 2 to 10 | 5M (the archive also has e12j2) | differ by up to a factor of 1.5 |
| `de` | every job released at 0, different deadlines | 3 | 10 to 28 (the page says 14 to 28) | |
| `df` | different release times and deadlines | 3 | 14 to 28 | |

At least four instances are infeasible: for de10j3m2, de10j3m3, de10j3m5
and de12j3m4, the root LP has no solution.

### Conversion

`hooker.py` reads `JobCount`, `MachineCount`, `machjob[m][j] = <p c f>`
(processing time, resource use and cost of job j on facility m), `Limit[m]`
(capacity) and `job[j] = <r d>` (release time and deadline), and writes them
as `duration`, `demand`, `cost`, `capacity`, `release` and `deadline`. The
converted files are identical to the prototype's, apart from the comment
line naming the script.

## Derived data

- `instances/root_duals.csv` (in git): the integer duals of each instance's
  root LP, scaled by 2^10, for the root cut of the plain model. They are
  computed here and contain none of the instance data. The file is
  committed because HiGHS need not return the same optimal duals on every
  platform, and the plain baseline should be the same model on every
  machine. They were computed with HiGHS 1.16.0. `hooker.py duals`
  recomputes them with the pinned HiGHS, and `prepare` writes them out as
  `published/rootcut/<name>.dzn`. Any integer duals of the right sign give
  a valid cut, so a HiGHS version that returns other duals would change the
  cut's strength but not its correctness.
- `results/reference.csv` (not in git, a raw result): the answers from a
  time-indexed MIP solved by HiGHS (`reference.py`), against which the
  analysis checks every proved optimum and every unsatisfiable answer.
