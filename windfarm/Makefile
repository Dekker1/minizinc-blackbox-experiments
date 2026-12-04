UNAME := $(shell uname -s)
ifeq ($(UNAME),Darwin)
  SHIM := bb/libbbshim.dylib
  SHIMFLAGS := -dynamiclib
else
  SHIM := bb/libbbshim.so
  SHIMFLAGS := -shared -fPIC
endif

BENCH ?= windfarm
RESULTS := results/$(BENCH)
PAPER ?= paper

# The list that was actually submitted, which bench.py staged beside the results.
# It matters: row numbers are positions in *that* file, and collect_bb.py inverts
# mzn-bench's task-id arithmetic against them. Analysing a subset run against the
# full models/<b>/instances.csv would attribute counters to the wrong instances.
INSTANCES := $(shell test -f $(RESULTS)/instances-submitted.csv \
                && echo $(RESULTS)/instances-submitted.csv \
                || echo models/$(BENCH)/instances.csv)

.PHONY: all shim check analyse clean
all: shim

shim: $(SHIM)
$(SHIM): bb/bbshim.c
	cc -O2 $(SHIMFLAGS) -o $@ $<

# Interface conformance plus the module self-checks. Fast; run it before trusting
# any result.
check: shim
	./smoketest/run.sh
	uv run python harness.py
	uv run python bb/protocol.py
	uv run python validate.py --demo
	uv run pytest -q tests

# Raw results -> the tables and figures the paper includes. Separate from the
# runs on purpose: redrawing a plot must never mean re-running the experiment.
#   make analyse
analyse:
	@echo "analysing $(RESULTS) against $(INSTANCES)"
	uv run mzn-bench collect-statistics $(RESULTS) $(RESULTS)/stats.csv
	uv run mzn-bench collect-objectives $(RESULTS) $(RESULTS)/objectives.csv
	uv run python -m analysis.collect_bb $(RESULTS) $(RESULTS)/stats.csv \
	    --instances $(INSTANCES) --benchmark $(BENCH)
	uv run python validate.py $(BENCH) $(RESULTS) $(RESULTS)/validated.csv \
	    --instances $(INSTANCES)
	uv run python -m analysis.tables $(BENCH) $(RESULTS)/validated.csv $(RESULTS)/stats.csv \
	    --instances $(INSTANCES) --out $(PAPER)
	uv run python -m analysis.plots $(BENCH) $(RESULTS)/objectives.csv \
	    --instances $(INSTANCES) --out $(PAPER)
	@# The wind farm is the one benchmark whose objective is shared with a
	@# published study, so our numbers can be set against those directly.
	@test "$(BENCH)" != windfarm || \
	    uv run python -m analysis.literature $(RESULTS)/validated.csv

# `mzn-bench check-solutions` is deliberately not run here. Its pytest plugin
# declares the `path` argument that pytest 8 removed, so it fails to load at all
# on a current pytest. validate.py covers the same ground and rather better: it
# checks each reported solution against the benchmark's own feasibility test,
# which cross-checks the MiniZinc model and the Python Problem against each
# other instead of re-running the model against itself.

clean:
	rm -f bb/libbbshim.* smoketest/libbbshim.*
