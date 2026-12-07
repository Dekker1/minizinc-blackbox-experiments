# liblp_relax: build it and its tests against the pinned HiGHS, then run the
# unit test and the unsound mutants. Run from here, or with make -C
# software/lp-relax. HIGHS_PREFIX is the install prefix that holds HiGHS
# 1.16.1 (software/install.sh highs); BUILD is the build directory.
HIGHS_PREFIX ?= ../install
BUILD ?= build
NICE ?= nice -n 10
JOBS ?= 4

PREFIX_ABS := $(abspath $(HIGHS_PREFIX))
MUTANTS := mutant_flip_sign mutant_off_by_one mutant_subst_offset mutant_fbbt_inward

.PHONY: all check test mutants clean

all:
	cmake -S . -B $(BUILD) -DCMAKE_BUILD_TYPE=Release -DLP_RELAX_TESTS=ON -DCMAKE_PREFIX_PATH=$(PREFIX_ABS) >/dev/null
	$(NICE) cmake --build $(BUILD) -j $(JOBS)

check: test mutants

# The test must pass: no unsound, impure or mismatched call, no weak bound
# where the LP is lp_bb's.
test: all
	$(NICE) ./$(BUILD)/test_lp_relax

# Each mutant must fail the test with unsound calls.
mutants: all
	@for m in $(MUTANTS); do \
	  out=$$($(NICE) ./$(BUILD)/$$m 2>&1 | tail -n 1); \
	  echo "$$m: $$out"; \
	  unsound=$$(echo "$$out" | sed -n 's/.*unsound=\([0-9]*\).*/\1/p'); \
	  if [ -z "$$unsound" ] || [ "$$unsound" -eq 0 ]; then \
	    echo "FAIL: $$m was not caught"; exit 1; \
	  fi; \
	done

clean:
	rm -rf $(BUILD)
