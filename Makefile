PYTHON ?= python3
.PHONY: report test preflight replay intervals
report:
	$(PYTHON) report.py
test:
	$(PYTHON) -m unittest discover -s tests
preflight:
	$(PYTHON) experiments/run.py main --code-only
	$(PYTHON) experiments/run.py ablation --code-only
	$(PYTHON) experiments/run.py stress
replay:
	$(PYTHON) experiments/replay.py --arm 'Full Static Cache'
	$(PYTHON) experiments/replay.py --arm Ours
intervals:
	@$(PYTHON) experiments/intervals.py
