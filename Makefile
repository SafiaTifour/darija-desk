.PHONY: install check lint type test fmt seed run bot eval redteam report docker

install:
	uv sync --locked

check: lint type test

lint:
	uv run ruff check .
	uv run ruff format --check .

type:
	uv run mypy src

test:
	uv run pytest --cov=darijadesk --cov-fail-under=85 --cov-report=term-missing

fmt:
	uv run ruff check --fix .
	uv run ruff format .

seed:
	uv run darijadesk seed

run:
	uv run darijadesk serve

bot:
	uv run darijadesk bot

eval:
	uv run darijadesk eval

redteam:
	uv run darijadesk redteam

report:
	uv run darijadesk report

docker:
	docker compose up --build
