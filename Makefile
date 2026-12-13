# OwlLens task runner for Linux/macOS/CI. On Windows use: .\owl <task>
PY ?= .venv/bin/python
DBT ?= $(CURDIR)/.venv/bin/dbt
export OWL_DATA_DIR ?= $(CURDIR)/data
COMPOSE = docker compose -f orchestration/docker-compose.yml

.PHONY: help setup generate dbt docs pipeline test lint format airflow-up airflow-down clean all

help:
	@echo "Tasks: setup generate dbt docs pipeline test lint format airflow-up airflow-down clean all"

setup:
	python3.11 -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r requirements-dev.txt

generate:
	$(PY) -m generator $(ARGS)

dbt:
	mkdir -p data/warehouse data/gold
	cd dbt && $(DBT) build --profiles-dir . $(ARGS)

docs:
	cd dbt && $(DBT) docs generate --profiles-dir . && $(DBT) docs serve --profiles-dir . --port 8081

pipeline: generate dbt

test:
	$(PY) -m pytest

lint:
	$(PY) -m ruff check generator tests orchestration
	$(PY) -m ruff format --check generator tests orchestration

format:
	$(PY) -m ruff format generator tests orchestration
	$(PY) -m ruff check --fix generator tests orchestration

airflow-up:
	AIRFLOW_UID=$$(id -u) $(COMPOSE) up --build -d

airflow-down:
	$(COMPOSE) down

clean:
	rm -rf data/bronze data/ground_truth data/gold data/warehouse dbt/target dbt/logs .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

all: pipeline test
