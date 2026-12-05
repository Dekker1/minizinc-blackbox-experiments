# The LP-relaxation experiment. Run from the repository root with make -C lp-relaxation,
# or from here. HiGHS and the blackbox come from ../software/install.sh highs lp_relaxation.
.PHONY: instances check

# Download the OR-Library files (checksummed), convert them, and compare the
# small instances with the committed files.
instances:
	uv run python instances/published.py prepare
	uv run python instances/published.py small --check

# Unit tests: the blackbox against brute force (soundness, strength, purity)
# and its two unsound mutants, the data, the validator and the harness.
# Then the solver cross-check.
check:
	uv run pytest -q tests
	uv run python crosscheck.py
