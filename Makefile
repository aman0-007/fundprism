.PHONY: up down build logs migrate-up migrate-down run-worker run-holdings \
        db-shell verify-data flush-cache reset-db bootstrap-prod deploy backup-db lint test openapi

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

# Read-only data completeness and sanity report (see db/verify_data.sql).
verify-data:
	docker compose exec -T db psql -q -v ON_ERROR_STOP=1 -U $(POSTGRES_USER) -d $(POSTGRES_DB) -f - < db/verify_data.sql

flush-cache:
	docker compose exec redis redis-cli FLUSHDB

reset-db:
	@if [ "$(APP_ENV)" = "production" ]; then \
		echo "Refusing to wipe the database: APP_ENV=production"; exit 1; fi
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
	@echo "6/7 Loading full AMFI AUM/TER history and rebuilding industry AUM from the loaded NAVs..."
	docker compose --profile tools run --rm worker python -m jobs.amfi_disclosures --full --rebuild-industry
	@echo "7/7 Computing peer ranks, portfolio stats, factor exposures and attribution (full history)..."
	docker compose --profile tools run --rm worker python -m jobs.monthly_analytics --full

# Update a running deployment after `git pull`: back up, rebuild images, migrate, restart,
# drop cache.
deploy:
	$(MAKE) backup-db
	docker compose build api
	docker compose --profile tools build worker
	$(MAKE) migrate-up
	docker compose up -d db redis api
	$(MAKE) flush-cache

# Compressed custom-format dump into ./backups (see BACKEND_GUIDE.md for restore).
backup-db:
	@mkdir -p backups
	docker compose exec -T db pg_dump -U $(POSTGRES_USER) -d $(POSTGRES_DB) -Fc \
		> backups/fundprism_$$(date +%Y%m%d_%H%M%S).dump
	@ls -lh backups | tail -1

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
