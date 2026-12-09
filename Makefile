PYTHON ?= python3
export PYTHONPATH := src
AS_OF ?= $(shell date +%F)

.PHONY: demo fixtures run1 run2 approve queue test clean

demo: fixtures run1 run2

fixtures:
	$(PYTHON) -m invoice_triage.make_fixtures --inbox inbox

run1:
	$(PYTHON) -m invoice_triage.pipeline run --inbox inbox --run-id demo-run-1 --as-of $(AS_OF) --threshold 10000

run2:
	$(PYTHON) -m invoice_triage.pipeline run --inbox inbox --run-id demo-run-2 --as-of $(AS_OF) --threshold 10000

queue:
	$(PYTHON) -m invoice_triage.pipeline queue

test:
	$(PYTHON) -m unittest discover -s tests -v

clean:
	rm -rf ledger inbox runs/demo-* .venv
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
