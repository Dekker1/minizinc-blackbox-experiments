# The transition experiment. Run from the repository root with make -C transitions,
# or from here. The blackboxes come from ../software/install.sh transitions.
.PHONY: instances check

# Build the suite and test instances and compare them with the manifest (about 30 s).
instances:
	uv run python make_instances.py --check

# Unit tests and data checks (about 15 s), then the solver cross-check (about 2 minutes).
check:
	uv run pytest -q tests
	uv run python crosscheck.py
