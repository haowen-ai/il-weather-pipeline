# Shortcuts for the commands in the README. Nothing here is required:
# every target is one or two plain `docker compose` commands.

COMPOSE ?= docker compose
BACKFILL_START ?= 2021-01-01

.DEFAULT_GOAL := help
.PHONY: help up down reset build logs ps test backfill run sample psql notebook notebook-run

help:  ## List the targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-13s %s\n", $$1, $$2}'

.env:
	cp .env.example .env

up: .env  ## Start everything (creates .env from .env.example if missing)
	$(COMPOSE) up -d --build

down:  ## Stop everything, keep the data
	$(COMPOSE) --profile notebook down

reset:  ## Stop everything and DELETE the database and Airflow logs
	$(COMPOSE) --profile notebook down --volumes

build:  ## Rebuild the images (needed after pyproject.toml changes)
	$(COMPOSE) build

logs:  ## Follow the logs of all services
	$(COMPOSE) logs -f --tail=100

ps:  ## Show service status
	$(COMPOSE) ps

test: .env  ## Run the test suite inside the Airflow image
	$(COMPOSE) --profile test run --rm --build test

backfill:  ## Load history from BACKFILL_START (default 2021-01-01) to today
	$(COMPOSE) exec airflow-scheduler airflow dags trigger illinois_weather \
		--conf '{"start_date": "$(BACKFILL_START)"}'

run:  ## Trigger one ordinary run now (the last 14 days)
	$(COMPOSE) exec airflow-scheduler airflow dags trigger illinois_weather

sample: .env  ## Start in sample mode: no network, replays data/sample/
	WEATHER_SOURCE=sample $(COMPOSE) up -d --build

psql:  ## Open psql on the weather database as the pipeline role
	$(COMPOSE) exec -e PGPASSWORD=$$(grep '^WEATHER_APP_PASSWORD=' .env | cut -d= -f2-) \
		postgres psql -h 127.0.0.1 -U weather_app weather

notebook: .env  ## Start JupyterLab for notebooks/eda.ipynb
	$(COMPOSE) --profile notebook up -d --build notebook
	@port=$$(grep -s '^NOTEBOOK_PORT=' .env | cut -d= -f2-); \
		echo "JupyterLab: http://localhost:$${port:-8888}/lab/tree/notebooks/eda.ipynb"

notebook-run: .env  ## Re-run every cell of the notebook and save the output
	$(COMPOSE) --profile notebook run --rm --build notebook \
		jupyter nbconvert --to notebook --execute --inplace notebooks/eda.ipynb
