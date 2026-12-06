# The ReLU network experiment. Run from the repository root with make -C relu,
# or from here. The blackbox comes from ../software/install.sh relu.
.PHONY: instances check

# Regenerate every instance and compare it with the committed file.
instances:
	uv run python instances/generate.py --check

# Unit tests and data checks, then the solver cross-check.
check:
	uv run pytest -q tests
	uv run python crosscheck.py
