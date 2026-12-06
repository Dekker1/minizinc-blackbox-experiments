# The planning and scheduling experiment. Run from the repository root with
# make -C planning-scheduling, or from here. The blackbox and HiGHS are
# lp-relaxation's, from ../software/install.sh highs lp_relaxation.
.PHONY: instances check

# Download Hooker's archive (checksummed; once per machine), convert it and
# write the root cuts. Nothing from the archive is in git.
instances:
	uv run python instances/hooker.py prepare

# Unit tests: instance conversion, validator (mutations and an event sweep
# against a direct count), reference MIP, root cut, model compilation for
# every configuration, harness and analysis. Then the solver cross-check.
check: instances
	uv run pytest -q tests
	uv run python crosscheck.py
