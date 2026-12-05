# Sources

Every instance comes from a size parameter, so nothing is downloaded.
`instances/generate.py` writes all of them, along with the known answers
in `instances/known.json`. The literature supplies the answers and, for
the rectangles, the choice of boxes. This file says where each comes from. The showcase study's survey has the page references and the
candidate lists
(`blackbox-showcases/study/packing/benchmarks/literature-notes.md`).

## Consecutive squares in the smallest square (`sq-nN`)

Squares of sides 1 to N go into the smallest enclosing square, whose side
is OEIS [A005842](https://oeis.org/A005842). The board in each file has
the side of a next-fit-decreasing shelf packing, an upper bound found
without solving.

- **Answers.** Korf (ICAPS 2004, Table 2) proves N ≤ 25, Simonis and
  O'Sullivan (CP 2008, Table 5) prove N = 26 and the OEIS entry lists the
  proofs up to N = 37. The generator holds the values from the OEIS entry.
- **Licence.** OEIS content is under CC BY-SA 4.0. Only the sequence
  values are used in `known.json`, with this attribution.

## Consecutive squares in a fixed rectangle (`rect-nN-WxH`)

Squares of sides 1 to N must fit into a fixed W × H box; this is a
decision problem. These are the subproblems the literature's optimal packers spend their
time on; they find the minimum-area box by testing candidate boxes in
order of increasing area.

- **Feasible boxes.** For N = 15 to 22, the optimal box from Huang and Korf
  (JAIR 2013, Table 8), DOI
  [10.1613/jair.3735](https://doi.org/10.1613/jair.3735).
- **Infeasible boxes.** Three candidates of at most the optimal area, from
  the candidate rule of Simonis and O'Sullivan (CP 2008, Eq. 1), DOI
  [10.1007/978-3-540-85958-1_4](https://doi.org/10.1007/978-3-540-85958-1_4).
  Huang and Korf find every optimal box, so any other candidate of at most
  that area is infeasible. Among the candidates, we take the most square ones
  and those tested last, which both papers report as the hardest to
  refute.
- **Small boxes.** Six boxes with N = 5 to 8, three feasible and three
  infeasible, are used for the cross-check. Their answers come from the same
  rule, and `brute.py` confirms them.

## Minimizing partridge packing (`partridge-nN`)

For k = 1 to N, k squares of side k go into the smallest enclosing square.
The problem, the board side 2 T_N (T_N = N(N + 1)/2) and the models
`lb-disj` and `cheb-shell` come from the post "Minimum Square Partridge
Packing with MiniZinc" (<https://zayenz.se/blog/post/minimizing-partridge-packing>,
a draft dated 2026-11-29). Its models, by Lagerkvist and Carlsson, are
under the MIT licence.

- **Answers.** The squares' total area is T_N², so the side is at least
  T_N. For N = 2 to 7, the optimum is proved to be T_N + 1. For N = 8 and 9,
  perfect packings exist and the optimum is T_N (36 and 45). For N = 10,
  the post reports a perfect tiling, which would make the optimum 55;
  `known.json` marks it as not proved because we have not seen that
  tiling. The post is the source for these values. We have not found the
  primary source for the perfect partridge tilings of N = 8 to 33.

## Misprints

Two printed boxes cannot be right because their area is below the total
area of the squares. Neither N is used here.

- Huang and Korf (2013) print 91 × 110 for N = 31. The correct box is 95 × 110.
- Korf (2003, 2004) prints 38 × 85 for N = 21. The correct box is 38 × 88, which
  Huang and Korf also give.

## Bibliographic data

The BibTeX entries in `report/packing.bib` follow the study's notes, which took
each entry from the paper's first page and the DOIs from Crossref. The
reference list of Huang and Korf (2013), read in the CP knowledge base,
agrees on the authors, editors, venues, volumes and pages of Korf (2003,
2004), Moffitt and Pollack (2006), Korf, Moffitt and Pollack (2010) and
Simonis and O'Sullivan (2008, 2011).
