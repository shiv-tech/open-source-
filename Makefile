.PHONY: install format lint typecheck test coverage check
install:
	uv sync --locked

format:
	uv run ruff check --fix .
	uv run ruff format .

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

test:
	uv run pytest

coverage:
	uv run pytest --cov=sensorflow --cov-report=term-missing --cov-report=xml --cov-fail-under=85

check: lint typecheck test

.PHONY: dashboard frontend-test e2e demo
dashboard:
	npm --prefix apps/dashboard ci
	npm --prefix apps/dashboard run build

frontend-test:
	npm --prefix apps/dashboard run lint
	npm --prefix apps/dashboard run typecheck
	npm --prefix apps/dashboard test

e2e:
	npm --prefix apps/dashboard run e2e

demo:
	uv run sensorflow demo
