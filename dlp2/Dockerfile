FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY requirements-person.txt .
RUN pip install --no-cache-dir -r requirements-person.txt

COPY app ./app

RUN useradd --create-home --uid 10001 dlp \
    && chown -R dlp:dlp /app
USER dlp

EXPOSE 443

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD ["python", "-m", "app.healthcheck"]

CMD ["python", "-m", "app.serve"]
