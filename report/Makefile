# Builds the preliminary-report template, which checks that the class, the
# preamble and the shared bibliography work together, and the three versions
# of the common report.
DOCS ?= prelim-template common-small common-medium common-large

.PHONY: all clean
all: $(DOCS:%=build/%.pdf)

build/%.pdf: %.tex preamble.tex references.bib lipics-v2021.cls common-overview.tex \
		common-caption.tex
	latexmk -pdf $<

clean:
	latexmk -C $(DOCS:%=%.tex)
	rm -rf build
