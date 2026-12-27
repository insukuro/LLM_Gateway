#!/bin/sh
# Запуск из lk. Для полной проверки нужны Docker Compose, uv и локальный .env.
set -eu
docker compose build api ocr
docker compose up -d --wait db cache
docker compose run --rm --no-deps -T ocr python check.py
cd backend
uv sync --frozen
uv run --frozen ruff check app tests migrations ../ocr
uv run --frozen ruff format --check app tests migrations ../ocr
uv run --frozen mypy --config-file ../../pyproject.toml app tests migrations
LK_INTEGRATION=1 LK_CONTAINERS=1 uv run --frozen python -m pytest -q
