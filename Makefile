# Top-level checks. Each experiment has its own run and analysis commands; see README.md.
.PHONY: check software-check common-check windfarm-check gini-spread-check transitions-check relu-check energy-check packing-check dispersion-check queueing-check lp-relaxation-check lp-relax-check lp-auto-check planning-scheduling-check highs-blackbox-check

check: software-check common-check windfarm-check gini-spread-check transitions-check relu-check energy-check packing-check dispersion-check queueing-check lp-relaxation-check lp-relax-check lp-auto-check planning-scheduling-check highs-blackbox-check

software-check:
	./software/check.sh

# The shared harness: its unit tests, then a small run set through mzn-bench,
# the wrapper and the collector on every pinned solver.
common-check:
	uv run pytest -q common/tests
	uv run python common/selftest/selftest.py

windfarm-check:
	$(MAKE) -C windfarm check

gini-spread-check:
	uv run pytest -q gini-spread/tests

transitions-check:
	$(MAKE) -C transitions check

relu-check:
	$(MAKE) -C relu check

energy-check:
	$(MAKE) -C energy check

packing-check:
	$(MAKE) -C packing check

dispersion-check:
	$(MAKE) -C dispersion check

queueing-check:
	$(MAKE) -C queueing check

lp-relaxation-check:
	$(MAKE) -C lp-relaxation check

# The propagator of the compiler's automatic LP relaxation: its unit test and unsound mutants.
lp-relax-check:
	$(MAKE) -C software/lp-relax check

lp-auto-check:
	$(MAKE) -C lp-auto check

planning-scheduling-check:
	$(MAKE) -C planning-scheduling check

highs-blackbox-check:
	./highs-blackbox/tests/run_toys.sh
	uv run pytest -q highs-blackbox/tests
