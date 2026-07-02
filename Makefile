.PHONY: test reproduce clean

PYTHON = PYTHONHASHSEED=0 /Users/home/Desktop/work/l2_simulator/l2/bin/python

test:
	$(PYTHON) -m pytest tests/ -v --cov=qsim --cov-report=term-missing; exit_code=$$?; if [ $$exit_code -eq 5 ]; then exit 0; else exit $$exit_code; fi

reproduce:
	$(PYTHON) -m qsim.runner --day 1 --horizons 100ms,1s,5s --output results/reproduce/

clean:
	rm -rf results/ .pytest_cache/ .coverage htmlcov/
