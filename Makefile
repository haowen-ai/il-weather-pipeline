# Shortcuts for the commands in the README. Nothing here is required:
# every target is one or two plain `docker compose` commands.

COMPOSE ?= docker compose
BACKFILL_START ?= 2021-01-01

.DEFAULT_GOAL := help
.PHONY: help up down reset build logs ps test backfill run sample psql notebook-run

help:  ## List the targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-13s %s\n", $$1, $$2}'

.env:
	cp .env.example .env

up: .env  ## Start everything (creates .env from .env.example if missing)
	$(COMPOSE) up -d --build

down:  ## Stop everything, keep the data
	$(COMPOSE) down

reset:  ## Stop everything and DELETE the database and Airflow logs
	$(COMPOSE) down --volumes

build:  ## Rebuild the images (needed after pyproject.toml changes)
	$(COMPOSE) build

logs:  ## Follow the logs of all services
	$(COMPOSE) logs -f --tail=100

ps:  ## Show service status
	$(COMPOSE) ps

test: .env  ## Run the test suite inside the Airflow image
	$(COMPOSE) --profile test run --rm --build test

# Right after `make up` the scheduler has not registered the DAG yet and the
# trigger fails with DagNotFound. Retry for up to two minutes in that case only.
trigger = for i in $$(seq 24); do \
		out=$$($(COMPOSE) exec -T airflow-scheduler airflow dags trigger illinois_weather $(1) 2>&1) \
			&& { echo "$$out"; exit 0; }; \
		echo "$$out" | grep -q DagNotFound || { echo "$$out"; exit 1; }; \
		if [ $$i = 1 ]; then echo "Waiting for the scheduler to load the DAG..."; fi; \
		sleep 5; \
	done; echo "$$out"; exit 1

backfill:  ## Load history from BACKFILL_START (default 2021-01-01) to today
	@$(call trigger,--conf '{"start_date": "$(BACKFILL_START)"}')

run:  ## Trigger one ordinary run now (the last 14 days)
	@$(call trigger,)

sample: .env  ## Start in sample mode: no network, replays data/sample/
	WEATHER_SOURCE=sample $(COMPOSE) up -d --build

psql:  ## Open psql on the weather database as the pipeline role
	$(COMPOSE) exec -e PGPASSWORD=$$(grep '^WEATHER_APP_PASSWORD=' .env | cut -d= -f2-) \
		postgres psql -h 127.0.0.1 -U weather_app weather

notebook-run:  ## Re-run every cell of notebooks/eda.ipynb and save the output
	$(COMPOSE) exec notebook \
		jupyter nbconvert --to notebook --execute --inplace notebooks/eda.ipynb
