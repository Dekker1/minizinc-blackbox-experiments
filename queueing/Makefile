# The queueing-control experiment. Run from the repository root with make -C queueing,
# or from here. The blackbox comes from ../software/install.sh queueing.
.PHONY: instances check

# Regenerate the small instances and the paper set's manifest and compare them
# with the committed files.
instances:
	uv run python instances/generate.py --check

# Unit tests, the library against brute force and a restatement of its rule,
# and data checks, then the solver cross-check.
check:
	uv run pytest -q tests
	uv run python crosscheck.py
