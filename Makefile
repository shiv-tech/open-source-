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
