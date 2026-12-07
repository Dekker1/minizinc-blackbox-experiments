# The automatic LP relaxation. Run from the repository root with make -C lp-auto, or from
# here. The compiler and the propagator come from ../software/install.sh minizinc lp-relax.
.PHONY: check

# The compiler pass (triggers, links, CP model unchanged, the hand-written LP reproduced),
# the annotated model copies, the family harness (rows and keys), and the challenge harness
# (selection, solution encoding, verdicts, structure checks).
check:
	uv run pytest -q tests
