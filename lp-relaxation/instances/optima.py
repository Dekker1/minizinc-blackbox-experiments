"""Published optima beyond what the OR-Library files carry.

MKP: proved optima of Chu and Beasley's instances, by our names (cb1-01 is
mkcbres.txt's 5.100-00). An instance not listed has no proved optimum here;
its .dzn carries known_optimum = 0 and the genetic algorithm's best value
(mkcbres.txt) as best_known.

- cb1 (5.100) and cb4 (10.100): solved to optimality with CPLEX by Chu and
  Beasley (J. Heuristics 4, 1998), as stated by Puchinger, Raidl and
  Pferschy (TU Wien report, 2007) and in arXiv:1708.07069. The values are
  the GA values of mkcbres.txt, which the table of Boussier's
  github.com/boussier/mkp-optimal-solutions (optimal_values.csv) repeats.
- cb7 (30.100): proved by Mansini and Speranza's CORAL (INFORMS J.
  Computing 24, 2012) according to that repository, which is not peer
  reviewed; six values exceed the GA values. We could not read CORAL's
  table itself, so MKP_BEST keeps them as best known values only (the
  .dzn's best_known), never as proved optima.
SOURCES.md has the URLs.

GAP_AD: (value, proved) for the minimisation instances gapa-1 .. gapd-6,
in file order (agents x jobs: 5x100, 5x200, 10x100, 10x200, 20x100,
20x200). From Yagiura, Ibaraki and Glover (EJOR 169, 2006, Table 6, "known
to be optimal"), Posta, Ferland and Michelon (CIRRELT-2011-17, Tables 1 and
2, for C and D) and Maehara and Murota (METR 2013-31, Table 5.5, for A).
gapd-6 (d20200) is open: 12241 is Yagiura et al.'s best known value
(Posta et al.: 12244, lower bound 12235).
"""


def _table(prefix: str, values: list[int]) -> dict[str, int]:
    return {f"{prefix}-{k + 1:02d}": v for k, v in enumerate(values)}


MKP: dict[str, int] = {
    **_table(
        "cb1",
        [
            24381, 24274, 23551, 23534, 23991, 24613, 25591, 23410, 24216, 24411,
            42757, 42545, 41968, 45090, 42218, 42927, 42009, 45020, 43441, 44554,
            59822, 62081, 59802, 60479, 61091, 58959, 61538, 61520, 59453, 59965,
        ],
    ),
    **_table(
        "cb4",
        [
            23064, 22801, 22131, 22772, 22751, 22777, 21875, 22635, 22511, 22702,
            41395, 42344, 42401, 45624, 41884, 42995, 43574, 42970, 42212, 41207,
            57375, 58978, 58391, 61966, 60803, 61437, 56377, 59391, 60205, 60633,
        ],
    ),
}  # fmt: skip

MKP_BEST: dict[str, int] = {
    **_table(
        "cb7",
        [
            21946, 21716, 20754, 21464, 21844, 22176, 21799, 21397, 22525, 20983,
            40767, 41308, 41630, 41041, 40889, 41058, 41062, 42719, 42230, 41700,
            57494, 60027, 58052, 60776, 58884, 60011, 58132, 59064, 58975, 60603,
        ],
    ),
}  # fmt: skip

GAP_AD: dict[str, tuple[int, bool]] = {
    **{f"gapa-{k + 1}": (v, True) for k, v in enumerate([1698, 3235, 1360, 2623, 1158, 2339])},
    **{f"gapb-{k + 1}": (v, True) for k, v in enumerate([1843, 3552, 1407, 2827, 1166, 2339])},
    **{f"gapc-{k + 1}": (v, True) for k, v in enumerate([1931, 3456, 1402, 2806, 1243, 2391])},
    **{f"gapd-{k + 1}": (v, True) for k, v in enumerate([6353, 12742, 6347, 12430, 6185])},
    "gapd-6": (12241, False),
}
