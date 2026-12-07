PYTHON ?= python

.PHONY: up down psql reset simulate load transform detect api web pipeline test
up:
	docker compose up -d --wait

down:
	docker compose down

psql:
	docker compose exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

reset:
	docker compose down -v
	docker compose up -d --wait

simulate:
	$(PYTHON) -m simulator.simulate

load:
	$(PYTHON) -m ingest.load_raw

transform:
	$(PYTHON) -m ingest.transform

detect:
	$(PYTHON) -m detection.rules
	$(PYTHON) -m detection.model
	$(PYTHON) -m detection.evaluate --out data/evaluation.json

api:
	$(PYTHON) -m uvicorn api.main:app --port 8000

web:
	npm --prefix web run dev

pipeline:
	$(PYTHON) -m station_pulse

test:
	$(PYTHON) -m pytest
