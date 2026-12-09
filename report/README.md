# Reports

This directory holds what all the reports share: the LIPIcs class, a preamble,
the bibliography of the solver stack and the template for an experiment's
preliminary report. It also holds the common report, which covers seven
experiments (transitions, ReLU, energy, packing, p-dispersion, queueing
control and the LP relaxation) in three lengths.

| file                     | contents |
|--------------------------|----------|
| `lipics-v2021.cls`       | LIPIcs class v3.1.3, with `cc-by.pdf`, `lipics-logo-bw.pdf` and `orcid.pdf`, from github.com/dagstuhl-publishing/styles at `2c1cab7`, under the LaTeX Project Public License (`LICENSE-lipics.md`) |
| `preamble.tex`           | packages, solver-name macros and `\generated`, which inputs a generated table or figure, or prints a placeholder until the analysis has run |
| `references.bib`         | entries for MiniZinc and its blackbox interface, the four solvers and mzn-bench. Each entry is checked against its DOI, the CP knowledge base or the project's own citation |
| `prelim-template.tex`    | the template every experiment's preliminary report starts from |
| `common-small.tex`       | the common report on three and a half pages, plus references: the overview table and a paragraph per experiment |
| `common-medium.tex`      | the common report on five and a half pages, plus references: method, the table, half a page per experiment and the lessons |
| `common-large.tex`       | the common report with one page per experiment, each with that experiment's summary table |
| `common-overview.tex`    | the overview table that all three versions share |
| `common-caption.tex`     | the overview table's caption, shared the same way |
| `latexmkrc`              | shared latexmk settings: PDF mode, output in `build/` and the experiments' bibliographies on the BibTeX path |
| `experiment-latexmkrc`   | the latexmkrc to copy into `<experiment>/report/`. It puts this directory on the TeX and BibTeX paths |

`make -C report` builds the template and the three versions of the common
report into `report/build/`. The template checks that the class, the preamble
and the bibliography work together.

The large version inputs each experiment's `report/final/summary.tex` (`best.tex`
for the LP relaxation), written by that experiment's analysis step, and prints a
placeholder for any that is missing.
The overview table is transcribed from those summary tables by
hand, and the prose quotes numbers from the experiments' preliminary reports.
Both describe the preliminary local runs. When the final runs replace them,
update the table and the numbers in the text from the new summary tables.

To start an experiment's preliminary report:

```sh
cp report/prelim-template.tex <experiment>/report/preliminary.tex
cp report/experiment-latexmkrc <experiment>/report/latexmkrc
cd <experiment>/report && latexmk preliminary
```

The analysis step writes its tables and figures to `<experiment>/report/data/`.
Figures are PGF, so their text is set in the report's own fonts.
