.PHONY: install run test

install:
	uv sync

run:
	uv run python basketwise_ai/run_service.py

test:
	uv run pytest
