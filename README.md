# dlp-service

DLP Interoperability API v1.0.0 — асинхронный сервис проверки текста.

## Установка

```bash
pip install -e .
```

## Запуск

```bash
# 1. Redis
docker run --rm -p 6379:6379 redis:7-alpine

# 2. API
cp .env.example .env  # поправьте токен
uv sync
uv run uvicorn app.main:app --port 8000

# 3. Worker (в отдельном терминале)
uv run arq app.workers.settings.WorkerSettings