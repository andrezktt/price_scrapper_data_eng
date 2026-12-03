FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy

WORKDIR /workspace

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace \
    MIGRATIONS_DIR=/workspace/infra/postgres/migrations

COPY collector/requirements.txt /workspace/collector/requirements.txt
RUN python3 -m pip install --no-cache-dir --upgrade pip && \
    python3 -m pip install --no-cache-dir -r /workspace/collector/requirements.txt

COPY app /workspace/app
COPY collector /workspace/collector
COPY infra/postgres/migrations /workspace/infra/postgres/migrations

CMD ["python3", "-m", "collector.main"]
