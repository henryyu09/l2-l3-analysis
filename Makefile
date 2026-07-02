.PHONY: test reproduce reproduce-backtest clean

PYTHON = PYTHONHASHSEED=0 .venv/bin/python

# Core tests for the adverse-selection model
test:
	$(PYTHON) -m pytest tests/test_adverse_targets.py tests/test_no_lookahead.py -v --tb=short -x; \
	exit_code=$$?; if [ $$exit_code -eq 5 ]; then exit 0; else exit $$exit_code; fi

# Full evaluation (Phase 1): metrics, plots, feature importance
reproduce:
	$(PYTHON) -m qsim.run_adverse

# Evaluation + dmid backtest (Phase 2): quartile analysis, U-shape plot
reproduce-backtest:
	RUN_BACKTEST=1 $(PYTHON) -m qsim.run_adverse

clean:
	rm -rf results/ .pytest_cache/ .coverage htmlcov/
