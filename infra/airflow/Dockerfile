FROM apache/airflow:2.10.4-python3.11

USER airflow

# Lightweight Docker SDK for orchestrating collector and Spark jobs without bloating Airflow image
RUN pip install --no-cache-dir docker==7.1.0
