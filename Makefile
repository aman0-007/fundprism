.PHONY: up down build logs migrate-up migrate-down run-worker run-holdings \
        db-shell flush-cache reset-db bootstrap-prod lint test openapi

-include .env
export

up:
	docker compose up -d db redis api

build:
	docker compose build

down:
	docker compose down

logs:
	docker compose logs -f api db redis

migrate-up:
	docker compose --profile tools run --rm migrate up

migrate-down:
	docker compose --profile tools run --rm migrate down 1

run-worker:
	docker compose --profile tools run --rm worker

run-holdings:
	docker compose --profile tools run --rm worker python -m jobs.monthly_holdings

db-shell:
	docker compose exec db psql -U $(POSTGRES_USER) -d $(POSTGRES_DB)

flush-cache:
	docker compose exec redis redis-cli FLUSHDB

reset-db:
	docker compose down -v
	docker compose up -d db redis
	@echo "Waiting for DB to be ready..."
	@sleep 5
	$(MAKE) migrate-up

bootstrap-prod:
	@echo "0/7 Applying database migrations..."
	$(MAKE) migrate-up
	@echo "1/7 Seeding all AMFI schemes into funds table..."
	docker compose --profile tools run --rm worker
	@echo "2/7 Seeding automated proxy benchmarks & mapping categories..."
	docker compose --profile tools run --rm worker python -m jobs.seed_benchmarks
	@echo "3/7 Backfilling 10+ year NAV history for all Direct Growth funds..."
	docker compose --profile tools run --rm worker python -m jobs.backfill_history
	@echo "4/7 Computing all quant metrics & chart series across full history..."
	docker compose --profile tools run --rm worker
	@echo "5/7 Syncing SEBI monthly holdings, AUM, and expense ratios..."
	docker compose --profile tools run --rm worker python -m jobs.monthly_holdings
	@echo "6/7 Rebuilding industry AUM and flow estimates from the loaded NAVs..."
	docker compose --profile tools run --rm worker python -m jobs.amfi_disclosures --rebuild-industry
	@echo "7/7 Computing peer ranks, portfolio stats, factor exposures and attribution (full history)..."
	docker compose --profile tools run --rm worker python -m jobs.monthly_analytics --full

lint:
	docker compose --profile tools run --rm worker ruff check .
	docker compose exec api ruff check .

test:
	docker compose --profile tools run --rm worker pytest
	docker compose exec api pytest

openapi:
	@mkdir -p docs
	docker compose exec -T api python -m scripts.export_openapi json > docs/openapi.json
	docker compose exec -T api python -m scripts.export_openapi yaml > docs/openapi.yaml
	docker compose exec -T api python -m scripts.export_openapi html > docs/swagger.html
	@echo "Wrote docs/openapi.json, docs/openapi.yaml, docs/swagger.html"
