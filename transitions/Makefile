# The transition experiment. Run from the repository root with make -C transitions,
# or from here. The blackboxes come from ../software/install.sh transitions.
.PHONY: instances check

# Build the suite and test instances and compare them with the manifest.
instances:
	uv run python make_instances.py --check

# Unit tests and data checks, then the solver cross-check.
check:
	uv run pytest -q tests
	uv run python crosscheck.py
