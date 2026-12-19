.PHONY: up down build logs migrate-up migrate-down run-worker db-shell reset-db

include .env
export

up:
	docker compose up -d db api

build:
	docker compose build

down:
	docker compose down

logs:
	docker compose logs -f api db

migrate-up:
	docker compose --profile tools run --rm migrate up

migrate-down:
	docker compose --profile tools run --rm migrate down 1

run-worker:
	docker compose --profile tools run --rm worker

db-shell:
	docker compose exec db psql -U $(POSTGRES_USER) -d $(POSTGRES_DB)

reset-db:
	docker compose down -v
	docker compose up -d db
	@echo "Waiting for DB to be ready..."
	@sleep 5
	$(MAKE) migrate-up