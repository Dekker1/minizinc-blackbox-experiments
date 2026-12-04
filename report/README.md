# Reports

This directory holds what all the reports share: the LIPIcs class, a preamble,
the bibliography of the solver stack, and the template for an experiment's
preliminary report. The common report's sources will live here too.

| file                     | contents |
|--------------------------|----------|
| `lipics-v2021.cls`       | LIPIcs class v3.1.3, with `cc-by.pdf`, `lipics-logo-bw.pdf` and `orcid.pdf`, from github.com/dagstuhl-publishing/styles at `2c1cab7`, under the LaTeX Project Public License (`LICENSE-lipics.md`) |
| `preamble.tex`           | packages, solver-name macros, and `\generated`, which inputs a generated table or figure, or prints a placeholder until the analysis has run |
| `references.bib`         | entries for MiniZinc and its blackbox interface, the four solvers and mzn-bench. Each entry is checked against its DOI, the CP knowledge base or the project's own citation |
| `prelim-template.tex`    | the template every experiment's preliminary report starts from |
| `latexmkrc`              | shared latexmk settings: PDF mode, output in `build/` |
| `experiment-latexmkrc`   | the latexmkrc to copy into `<experiment>/report/`. It puts this directory on the TeX and BibTeX paths |

`make -C report` builds the template into `report/build/`. This checks that the
class, the preamble and the bibliography work together.

To start an experiment's preliminary report:

```sh
cp report/prelim-template.tex <experiment>/report/preliminary.tex
cp report/experiment-latexmkrc <experiment>/report/latexmkrc
cd <experiment>/report && latexmk preliminary
```

The analysis step writes its tables and figures to `<experiment>/report/data/`.
Figures are PGF, so their text is set in the report's own fonts.
