VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
CLI := $(VENV)/bin/psx-scraper

.PHONY: setup test demo sample-demo clean

setup:
	python3 -m venv $(VENV)
	$(PIP) install -e '.[dev]'

test:
	$(PYTHON) -m pytest -q

demo:
	$(CLI) --db psx.db demo --out dashboard.html

sample-demo:
	$(PYTHON) examples/build_sample_db.py --db sample.db --force
	$(CLI) --db sample.db dashboard --out sample-dashboard.html
	@echo "Open sample-dashboard.html in any browser"

clean:
	rm -f psx.db psx.db-shm psx.db-wal sample.db sample-dashboard.html dashboard.html
