.DEFAULT_GOAL := run

HOST ?= 127.0.0.1
PORT ?= 8000

.PHONY: run setup

run: .env
	uv run --locked uvicorn src.entrypoint.api:app --reload --host "$(HOST)" --port "$(PORT)"

setup: .env
	uv sync --locked

.env:
	cp -n .env.example .env
