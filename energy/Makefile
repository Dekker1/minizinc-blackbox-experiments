# The fixed-energy experiment. Run from the repository root with make -C energy,
# or from here. The blackbox comes from ../software/install.sh energy.
.PHONY: instances check

# Regenerate every instance and compare it with the committed file.
instances:
	uv run python instances/generate.py --check

# Unit tests, the C++ brute-force test and data checks (about a minute), then the
# solver cross-check (585 short runs, about 5 minutes).
check:
	uv run pytest -q tests
	uv run python crosscheck.py
