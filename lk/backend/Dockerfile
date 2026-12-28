FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && useradd --uid 10001 --no-create-home lk
ENV PATH="/srv/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
COPY app app
COPY migrations migrations
COPY alembic.ini .
RUN mkdir /uploads /jobs /deletions && chown lk:lk /uploads /jobs /deletions
USER lk
CMD ["uvicorn","app.main:create_app","--factory","--host","0.0.0.0","--no-access-log","--limit-concurrency","48"]
