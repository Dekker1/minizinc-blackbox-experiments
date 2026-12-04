# Builds the preliminary-report template, which checks that the class, the
# preamble and the shared bibliography work together. The common report's
# sources join this directory later.
DOCS ?= prelim-template

.PHONY: all clean
all: $(DOCS:%=build/%.pdf)

build/%.pdf: %.tex preamble.tex references.bib lipics-v2021.cls
	latexmk -pdf $<

clean:
	latexmk -C $(DOCS:%=%.tex)
	rm -rf build
