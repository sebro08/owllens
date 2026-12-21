# OwlLens task runner for Linux/macOS/CI. On Windows use: .\owl <task>
PY ?= .venv/bin/python
DBT ?= $(CURDIR)/.venv/bin/dbt
export OWL_DATA_DIR ?= $(CURDIR)/data
COMPOSE = docker compose -f orchestration/docker-compose.yml

.PHONY: help setup generate dbt docs ml mlflow-ui score dashboard pipeline test lint format airflow-up airflow-down clean all

help:
	@echo "Tasks: setup generate dbt docs ml mlflow-ui score dashboard pipeline test lint format airflow-up airflow-down clean all"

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

ml:
	$(PY) -m ml $(ARGS)

mlflow-ui:
	$(PY) -m mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db --port 5000

score:
	$(PY) -m ml score $(ARGS)

dashboard:
	$(PY) -m streamlit run dashboard/app.py --server.port 8501

pipeline: generate dbt ml

test:
	$(PY) -m pytest

lint:
	$(PY) -m ruff check generator ml tests orchestration dashboard
	$(PY) -m ruff format --check generator ml tests orchestration dashboard

format:
	$(PY) -m ruff format generator ml tests orchestration dashboard
	$(PY) -m ruff check --fix generator ml tests orchestration dashboard

airflow-up:
	AIRFLOW_UID=$$(id -u) $(COMPOSE) up --build -d

airflow-down:
	$(COMPOSE) down

clean:
	rm -rf data/bronze data/ground_truth data/gold data/warehouse data/ml data/scores dbt/target dbt/logs .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

all: pipeline test
