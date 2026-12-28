#!/bin/sh
# Полный прогон собирает образы. Для разработки достаточно локальной .venv и БД.
set -eu
cd "$(dirname "$0")"

case "${1:-full}" in
    quick) mode=quick ;;
    full) mode=full ;;
    *) echo "Использование: sh check.sh [quick|full] [аргументы pytest]" >&2; exit 2 ;;
esac
if [ "$#" -gt 0 ]; then shift; fi

if [ "$mode" = full ]; then
    docker compose build api ocr
    docker compose run --rm --no-deps -T ocr python check.py
fi
docker compose up -d --wait db cache

cd backend
if [ "$mode" = full ] || [ ! -x .venv/bin/pytest ]; then
    uv sync --frozen
fi

.venv/bin/ruff check app stubs tests migrations ../ocr
.venv/bin/ruff format --check app stubs tests migrations ../ocr
.venv/bin/mypy --config-file ../../pyproject.toml app stubs tests migrations

export LK_INTEGRATION=1
if [ "$mode" = full ]; then
    export LK_CONTAINERS=1
else
    export LK_CONTAINERS=0
fi
.venv/bin/python -m pytest -q "$@"
