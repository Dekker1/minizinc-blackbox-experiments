# The square-packing experiment. Run from the repository root with make -C packing,
# or from here. The blackbox comes from ../software/install.sh packing.
.PHONY: instances check

# Regenerate every instance and known.json and compare them with the committed files.
instances:
	uv run python instances/generate.py --check

# Unit tests, the C++ brute-force test and data checks (seconds), then the
# solver cross-check (1,883 short runs).
check:
	uv run pytest -q tests
	uv run python crosscheck.py
