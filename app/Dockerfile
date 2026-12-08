FROM python:3.11-slim

WORKDIR /workspace

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace \
    MIGRATIONS_DIR=/workspace/infra/postgres/migrations

COPY app/requirements.txt /workspace/app/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip && \
    python -m pip install --no-cache-dir -r /workspace/app/requirements.txt

COPY .streamlit /workspace/.streamlit
COPY app /workspace/app
COPY alerts /workspace/alerts
COPY infra/postgres/migrations /workspace/infra/postgres/migrations

EXPOSE 8501

CMD ["streamlit", "run", "app/streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
