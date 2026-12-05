# The p-dispersion experiment. Run from the repository root with make -C dispersion,
# or from here. The blackbox comes from ../software/install.sh dispersion.
.PHONY: instances check

# Regenerate the small instances and compare them with the committed files.
instances:
	uv run python instances/generate.py --check

# Unit tests, the library against a restatement of its rule, and data checks,
# then the solver cross-check.
check:
	uv run pytest -q tests
	uv run python crosscheck.py
