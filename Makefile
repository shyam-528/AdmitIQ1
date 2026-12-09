# AdmitIQ developer commands. Requires Docker Compose v2 and a .env file
# (copy .env.example to .env first).

COMPOSE ?= docker compose

.PHONY: help up down logs build api-shell migrate revision test lint typecheck format

help:
	@echo "AdmitIQ developer commands:"
	@echo ""
	@echo "  make up          Start postgres, redis, api, worker and web"
	@echo "  make down        Stop and remove the containers"
	@echo "  make logs        Follow logs from all services"
	@echo "  make build       Build the Docker images"
	@echo "  make api-shell   Open a shell in the api container"
	@echo "  make migrate     Apply Alembic migrations"
	@echo "  make revision    Autogenerate a migration: make revision m=\"message\""
	@echo "  make test        Run the API test suite"
	@echo "  make lint        Run ruff check and ruff format --check"
	@echo "  make typecheck   Run mypy"
	@echo "  make format      Format the API code with ruff"

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f

build:
	$(COMPOSE) build

api-shell:
	$(COMPOSE) exec api bash

migrate:
	$(COMPOSE) run --rm api alembic upgrade head

revision:
	$(COMPOSE) run --rm api alembic revision --autogenerate -m "$(m)"

# Tests run inside the api container, where Postgres is the compose service
# "postgres:5432" - not localhost:55432, which is only the host-published port.
# POSTGRES_* come from the api service's env_file (.env); host-based pytest runs
# keep using TEST_DATABASE_URL on localhost:55432.
test:
	$(COMPOSE) run --rm --no-deps api sh -c 'TEST_DATABASE_URL="postgresql+psycopg://$${POSTGRES_USER:-admitiq}:$${POSTGRES_PASSWORD:-admitiq-local-dev}@postgres:5432/$${POSTGRES_DB:-admitiq}_test" pytest'

lint:
	$(COMPOSE) run --rm --no-deps api ruff check .
	$(COMPOSE) run --rm --no-deps api ruff format --check .

typecheck:
	$(COMPOSE) run --rm --no-deps api mypy

format:
	$(COMPOSE) run --rm --no-deps api ruff format .
