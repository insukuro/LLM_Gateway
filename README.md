# dlp-service

DLP Interoperability API v1.0.0 — асинхронный сервис проверки текста
перед отправкой в LLM.

## Запуск

```bash
cp .env.example .env
uv sync
docker run --rm -p 6379:6379 redis:7-alpine
uv run uvicorn app.main:app --port 8000
uv run arq app.workers.settings.WorkerSettings
```

## Тесты

```bash
uv run pytest
# 50 passed, 1 xfailed
```