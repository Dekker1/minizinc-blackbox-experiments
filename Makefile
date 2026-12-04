# Top-level checks. Each experiment has its own run and analysis commands; see README.md.
.PHONY: check software-check windfarm-check gini-spread-check

check: software-check windfarm-check gini-spread-check

software-check:
	./software/check.sh

windfarm-check:
	$(MAKE) -C windfarm check

gini-spread-check:
	uv run pytest -q gini-spread/tests
