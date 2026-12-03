"""Etapa 5 — Apache Airflow DAG orchestrating the end-to-end Medallion + Telegram pipeline.

Task topology:
    collect_wishlist_prices
      >> kafka_to_bronze
      >> bronze_to_silver
      >> silver_to_gold
      >> dispatch_telegram_alerts

Supports runtime overrides via `dag_run.conf`, e.g.:
    {"scraper_mode": "mock"}
    {"scraper_mode": "playwright"}
    {"skip_collect": true}
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import os
import sys
from typing import Any

# Ensure `/opt/airflow` is importable so `alerts` package resolves inside Airflow tasks
for _candidate_path in ("/opt/airflow", os.path.dirname(os.path.dirname(os.path.dirname(__file__)))):
    if _candidate_path and _candidate_path not in sys.path:
        sys.path.insert(0, _candidate_path)

logger = logging.getLogger(__name__)

DAG_ID = "price_monitor_medallion_pipeline"
DAG_SCHEDULE = "0 */6 * * *"
TASK_PIPELINE_ORDER = (
    "collect_wishlist_prices",
    "kafka_to_bronze",
    "bronze_to_silver",
    "silver_to_gold",
    "dispatch_telegram_alerts",
)
SPARK_JOBS = {
    "kafka_to_bronze": "/opt/spark/jobs/kafka_to_bronze.py",
    "bronze_to_silver": "/opt/spark/jobs/bronze_to_silver.py",
    "silver_to_gold": "/opt/spark/jobs/silver_to_gold.py",
}


def _get_docker_client():
    import docker

    try:
        return docker.from_env()
    except Exception as exc:
        raise RuntimeError(
            "Unable to connect to Docker Engine via /var/run/docker.sock. "
            "Verify docker.sock is mounted into airflow-scheduler and accessible."
        ) from exc


def build_collector_env(scraper_mode_override: str | None = None) -> dict[str, str]:
    """Assemble runtime environment variables for the ephemeral collector container."""
    mode = (scraper_mode_override or os.environ.get("SCRAPER_MODE", "mock")).strip().lower()
    if mode not in ("mock", "playwright"):
        raise ValueError(f"Unsupported scraper_mode='{mode}'. Expected 'mock' or 'playwright'.")

    return {
        "POSTGRES_HOST": os.environ.get("POSTGRES_HOST", "postgres"),
        "POSTGRES_PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "POSTGRES_USER": os.environ.get("POSTGRES_USER", "price_admin"),
        "POSTGRES_PASSWORD": os.environ.get("POSTGRES_PASSWORD", "change_me_postgres_dev"),
        "APP_DB_NAME": os.environ.get("APP_DB_NAME", "price_monitor"),
        "KAFKA_BOOTSTRAP_SERVERS": os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
        "KAFKA_RAW_TOPIC": os.environ.get("KAFKA_RAW_TOPIC", "ecommerce.prices.raw"),
        "SCRAPER_MODE": mode,
        "SCRAPER_MIN_DELAY_SEC": os.environ.get("SCRAPER_MIN_DELAY_SEC", "3"),
        "SCRAPER_MAX_DELAY_SEC": os.environ.get("SCRAPER_MAX_DELAY_SEC", "8"),
        "SCRAPER_TIMEOUT_MS": os.environ.get("SCRAPER_TIMEOUT_MS", "30000"),
    }


def run_collector_task(**context: Any) -> dict[str, Any]:
    """Launch an ephemeral collector container on `price_scrapper_net` and stream its logs."""
    dag_run = context.get("dag_run")
    conf = (dag_run.conf or {}) if dag_run is not None else {}

    if bool(conf.get("skip_collect", False)):
        logger.info("Skipping collection because dag_run.conf['skip_collect']=true.")
        return {"skipped": True}

    image = os.environ.get("COLLECTOR_IMAGE", "price-scrapper-collector:3.11")
    network = os.environ.get("DOCKER_NETWORK", "price_scrapper_net")
    env = build_collector_env(scraper_mode_override=conf.get("scraper_mode"))

    logger.info(
        "Starting collector container (image=%s, network=%s, mode=%s)",
        image,
        network,
        env["SCRAPER_MODE"],
    )

    client = _get_docker_client()
    container = None
    try:
        container = client.containers.run(
            image=image,
            environment=env,
            network=network,
            detach=True,
            mem_limit="1g",
        )
        for chunk in container.logs(stream=True, follow=True):
            line = chunk.decode("utf-8", errors="replace").rstrip()
            if line:
                logger.info("[collector] %s", line)

        wait_result = container.wait()
        exit_code = int(wait_result.get("StatusCode", 1))
        if exit_code != 0:
            raise RuntimeError(f"Collector container exited with non-zero status code {exit_code}")

        return {"skipped": False, "scraper_mode": env["SCRAPER_MODE"], "exit_code": exit_code}
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception as cleanup_exc:
                logger.warning("Failed to remove collector container: %s", cleanup_exc)
        client.close()


def run_spark_job_task(job_key: str, **_context: Any) -> dict[str, Any]:
    """Execute a PySpark job inside `ps-spark-master` via Docker Exec API."""
    if job_key not in SPARK_JOBS:
        raise ValueError(f"Unknown Spark job key '{job_key}'. Expected one of {list(SPARK_JOBS)}")

    job_path = SPARK_JOBS[job_key]
    container_name = os.environ.get("SPARK_MASTER_CONTAINER", "ps-spark-master")
    spark_master_url = os.environ.get("SPARK_MASTER_URL", "spark://spark-master:7077")
    command = [
        "/opt/spark/bin/spark-submit",
        "--master",
        spark_master_url,
        job_path,
    ]

    logger.info("Submitting Spark job '%s' on container '%s': %s", job_key, container_name, " ".join(command))

    client = _get_docker_client()
    try:
        container = client.containers.get(container_name)
        exec_instance = client.api.exec_create(
            container.id,
            cmd=command,
            stdout=True,
            stderr=True,
        )
        exec_id = exec_instance["Id"]
        for chunk in client.api.exec_start(exec_id, stream=True):
            for line in chunk.decode("utf-8", errors="replace").splitlines():
                if line.strip():
                    logger.info("[%s] %s", job_key, line)

        inspect_data = client.api.exec_inspect(exec_id)
        exit_code = int(inspect_data.get("ExitCode", 1))
        if exit_code != 0:
            raise RuntimeError(f"Spark job '{job_key}' ({job_path}) failed with exit code {exit_code}")

        return {"job_key": job_key, "job_path": job_path, "exit_code": exit_code}
    finally:
        client.close()


def run_telegram_alerts_task(**_context: Any) -> dict[str, int]:
    """Run the idempotent Telegram alert dispatcher directly inside Airflow."""
    from alerts.service import run_alert_dispatch

    summary = run_alert_dispatch()
    logger.info("Telegram alert dispatch summary: %s", summary)
    if summary.get("failed", 0) > 0 and summary.get("sent", 0) == 0:
        raise RuntimeError(f"All Telegram alert deliveries failed: {summary}")
    return summary


def build_dag():
    from airflow import DAG
    from airflow.operators.python import PythonOperator

    default_args = {
        "owner": "data-engineering",
        "depends_on_past": False,
        "retries": 1,
        "retry_delay": timedelta(minutes=2),
    }

    with DAG(
        dag_id=DAG_ID,
        description="End-to-end Price Scrapper pipeline: Wishlist Collector -> Bronze -> Silver -> Gold -> Telegram Alerts",
        default_args=default_args,
        start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        schedule=DAG_SCHEDULE,
        catchup=False,
        max_active_runs=1,
        tags=["price-scrapper", "medallion", "delta-lake", "telegram"],
    ) as dag:
        collect_task = PythonOperator(
            task_id="collect_wishlist_prices",
            python_callable=run_collector_task,
        )
        bronze_task = PythonOperator(
            task_id="kafka_to_bronze",
            python_callable=run_spark_job_task,
            op_kwargs={"job_key": "kafka_to_bronze"},
        )
        silver_task = PythonOperator(
            task_id="bronze_to_silver",
            python_callable=run_spark_job_task,
            op_kwargs={"job_key": "bronze_to_silver"},
        )
        gold_task = PythonOperator(
            task_id="silver_to_gold",
            python_callable=run_spark_job_task,
            op_kwargs={"job_key": "silver_to_gold"},
        )
        alerts_task = PythonOperator(
            task_id="dispatch_telegram_alerts",
            python_callable=run_telegram_alerts_task,
        )

        collect_task >> bronze_task >> silver_task >> gold_task >> alerts_task

    return dag


# Instantiate DAG at module level for Airflow DagBag discovery (guarded for offline unit tests)
try:
    price_monitor_medallion_pipeline = build_dag()
except ImportError:
    price_monitor_medallion_pipeline = None
