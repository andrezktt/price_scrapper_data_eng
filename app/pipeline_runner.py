"""Thread-safe ephemeral pipeline orchestrator triggered from the Streamlit UI.

Wakes heavy Data Engineering containers (`seaweedfs`, `kafka`, `spark-master`,
`spark-worker`), runs the full Medallion + Telegram alert flow in a background thread,
and always stops heavy containers in `finally` to preserve the ~160 MB idle footprint
(`postgres` + `streamlit` only).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import os
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

TOTAL_STEPS = 6
MAX_LOG_LINES = 150

SPARK_JOBS: tuple[tuple[str, str, str], ...] = (
    ("kafka_to_bronze", "Spark: Kafka → Bronze Delta", "/opt/spark/jobs/kafka_to_bronze.py"),
    ("bronze_to_silver", "Spark: Bronze → Silver Delta", "/opt/spark/jobs/bronze_to_silver.py"),
    ("silver_to_gold", "Spark: Silver → Gold Delta + Postgres", "/opt/spark/jobs/silver_to_gold.py"),
)

STOP_HEAVY_CONTAINERS: tuple[str, ...] = (
    "ps-kafka",
    "ps-spark-worker",
    "ps-spark-master",
    "ps-seaweedfs",
)


@dataclass(frozen=True)
class PipelineSnapshot:
    run_id: int
    status: str  # "idle" | "running" | "success" | "error"
    step_index: int
    total_steps: int
    step_label: str
    started_at: datetime | None
    finished_at: datetime | None
    error_message: str | None
    alert_summary: dict[str, int] | None
    logs: tuple[str, ...]

    @property
    def is_running(self) -> bool:
        return self.status == "running"

    @property
    def progress(self) -> float:
        if self.status == "success":
            return 1.0
        if self.total_steps <= 0:
            return 0.0
        return max(0.0, min(1.0, self.step_index / self.total_steps))

    @property
    def duration_seconds(self) -> int | None:
        if self.started_at is None:
            return None
        end = self.finished_at or datetime.now(timezone.utc)
        return max(0, int((end - self.started_at).total_seconds()))


def _default_docker_client_factory():
    import docker

    try:
        return docker.from_env()
    except Exception as exc:
        raise RuntimeError(
            "Não foi possível conectar ao Docker Engine (/var/run/docker.sock). "
            "Verifique se o socket está montado no serviço streamlit."
        ) from exc


def _default_alert_dispatcher() -> dict[str, int]:
    from alerts.service import run_alert_dispatch

    return run_alert_dispatch()


def build_collector_env() -> dict[str, str]:
    """Assemble environment variables for the ephemeral Playwright/Mock collector container."""
    mode = os.environ.get("SCRAPER_MODE", "playwright").strip().lower()
    if mode not in ("mock", "playwright"):
        mode = "playwright"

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


def _should_auto_stop_heavy() -> bool:
    return os.environ.get("EPHEMERAL_AUTO_STOP", "true").strip().lower() not in ("0", "false", "no")


class PipelineRunner:
    """Thread-safe runner executing the full ephemeral Medallion + Telegram pipeline."""

    def __init__(
        self,
        docker_client_factory: Callable[[], Any] = _default_docker_client_factory,
        alert_dispatcher: Callable[[], dict[str, int]] = _default_alert_dispatcher,
        sleep_fn: Callable[[float], None] = time.sleep,
        health_timeout_sec: int = 120,
    ) -> None:
        self._docker_client_factory = docker_client_factory
        self._alert_dispatcher = alert_dispatcher
        self._sleep = sleep_fn
        self._health_timeout_sec = health_timeout_sec

        self._lock = threading.Lock()
        self._run_id = 0
        self._status = "idle"
        self._step_index = 0
        self._step_label = "Pronto para executar"
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._error_message: str | None = None
        self._alert_summary: dict[str, int] | None = None
        self._logs: list[str] = []

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._status == "running"

    def get_snapshot(self) -> PipelineSnapshot:
        with self._lock:
            return PipelineSnapshot(
                run_id=self._run_id,
                status=self._status,
                step_index=self._step_index,
                total_steps=TOTAL_STEPS,
                step_label=self._step_label,
                started_at=self._started_at,
                finished_at=self._finished_at,
                error_message=self._error_message,
                alert_summary=dict(self._alert_summary) if self._alert_summary is not None else None,
                logs=tuple(self._logs),
            )

    def _append_log(self, message: str) -> None:
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        logger.info("[pipeline] %s", message)
        with self._lock:
            self._logs.append(line)
            if len(self._logs) > MAX_LOG_LINES:
                self._logs = self._logs[-MAX_LOG_LINES:]

    def _set_step(self, step_index: int, label: str) -> None:
        with self._lock:
            self._step_index = step_index
            self._step_label = label
        self._append_log(f"Etapa {step_index}/{TOTAL_STEPS}: {label}")

    def start_background(self) -> bool:
        """Launch the full pipeline in a background daemon thread; returns False if already running."""
        with self._lock:
            if self._status == "running":
                return False
            self._run_id += 1
            self._status = "running"
            self._step_index = 0
            self._step_label = "Inicializando pipeline..."
            self._started_at = datetime.now(timezone.utc)
            self._finished_at = None
            self._error_message = None
            self._alert_summary = None
            self._logs = []

        worker = threading.Thread(
            target=self._run_internal,
            name=f"price-scrapper-pipeline-{self._run_id}",
            daemon=True,
        )
        worker.start()
        return True

    def run_sync(self) -> PipelineSnapshot:
        """Execute synchronously (primarily for deterministic unit testing)."""
        with self._lock:
            if self._status == "running":
                return self.get_snapshot()
            self._run_id += 1
            self._status = "running"
            self._step_index = 0
            self._step_label = "Inicializando pipeline..."
            self._started_at = datetime.now(timezone.utc)
            self._finished_at = None
            self._error_message = None
            self._alert_summary = None
            self._logs = []

        self._run_internal()
        return self.get_snapshot()

    def _get_container_or_fail(self, client: Any, container_name: str):
        try:
            return client.containers.get(container_name)
        except Exception as exc:
            raise RuntimeError(
                f"Container '{container_name}' não encontrado. "
                "Crie os serviços uma vez com: docker compose create seaweedfs seaweedfs-init kafka kafka-init spark-master spark-worker"
            ) from exc

    def _start_and_wait_healthy(self, client: Any, container_names: tuple[str, ...]) -> None:
        containers = [self._get_container_or_fail(client, name) for name in container_names]
        for container in containers:
            container.reload()
            if container.status != "running":
                self._append_log(f"Iniciando container {container.name}...")
                container.start()

        deadline = time.monotonic() + self._health_timeout_sec
        while time.monotonic() < deadline:
            pending: list[str] = []
            for container in containers:
                container.reload()
                state = container.attrs.get("State", {})
                status = str(container.status or state.get("Status", "")).lower()
                if status in ("exited", "dead"):
                    raise RuntimeError(f"Container '{container.name}' encerrou inesperadamente (status={status}).")

                health = state.get("Health")
                if health is not None:
                    if str(health.get("Status", "")).lower() != "healthy":
                        pending.append(container.name)
                elif status != "running":
                    pending.append(container.name)

            if not pending:
                return
            self._sleep(2.0)

        raise RuntimeError(
            f"Timeout ({self._health_timeout_sec}s) aguardando healthcheck de: {', '.join(container_names)}"
        )

    def _run_optional_init_container(self, client: Any, container_name: str) -> None:
        try:
            container = client.containers.get(container_name)
        except Exception:
            return
        container.reload()
        if container.status != "running":
            container.start()
        result = container.wait(timeout=60)
        exit_code = int(result.get("StatusCode", 0))
        if exit_code != 0:
            raise RuntimeError(f"Container init '{container_name}' falhou com código {exit_code}.")

    def _run_collector_container(self, client: Any) -> None:
        image = os.environ.get("COLLECTOR_IMAGE", "price-scrapper-collector:3.11")
        network = os.environ.get("DOCKER_NETWORK", "price_scrapper_net")
        env = build_collector_env()

        self._append_log(f"Executando coletor (modo={env['SCRAPER_MODE']}, imagem={image})...")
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
                for line in chunk.decode("utf-8", errors="replace").splitlines():
                    clean = line.strip()
                    if clean:
                        self._append_log(f"[collector] {clean}")

            wait_result = container.wait()
            exit_code = int(wait_result.get("StatusCode", 1))
            if exit_code != 0:
                raise RuntimeError(f"Coletor falhou com código de saída {exit_code}.")
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception as exc:
                    self._append_log(f"Aviso ao remover container efêmero do coletor: {exc}")

    def _run_spark_job(self, client: Any, job_key: str, job_path: str) -> None:
        spark_container_name = os.environ.get("SPARK_MASTER_CONTAINER", "ps-spark-master")
        spark_master_url = os.environ.get("SPARK_MASTER_URL", "spark://spark-master:7077")
        container = self._get_container_or_fail(client, spark_container_name)

        cmd = [
            "/opt/spark/bin/spark-submit",
            "--master",
            spark_master_url,
            job_path,
        ]
        exec_instance = client.api.exec_create(container.id, cmd=cmd, stdout=True, stderr=True)
        exec_id = exec_instance["Id"]

        for chunk in client.api.exec_start(exec_id, stream=True):
            for line in chunk.decode("utf-8", errors="replace").splitlines():
                clean = line.strip()
                if clean and (
                    clean.startswith("[INFO]")
                    or clean.startswith("[OK]")
                    or clean.startswith("===")
                    or "ERROR" in clean
                    or "Exception" in clean
                ):
                    self._append_log(f"[{job_key}] {clean}")

        inspect_data = client.api.exec_inspect(exec_id)
        exit_code = int(inspect_data.get("ExitCode", 1))
        if exit_code != 0:
            raise RuntimeError(f"Job PySpark '{job_key}' falhou com código {exit_code}.")

    def _stop_heavy_containers(self, client: Any) -> None:
        if not _should_auto_stop_heavy():
            self._append_log("EPHEMERAL_AUTO_STOP=false: mantendo motores ligados.")
            return

        self._append_log("Encerrando motores pesados para liberar RAM...")
        for name in STOP_HEAVY_CONTAINERS:
            try:
                container = client.containers.get(name)
                container.reload()
                if container.status == "running":
                    container.stop(timeout=15)
            except Exception as exc:
                self._append_log(f"Aviso ao parar '{name}': {exc}")
        self._append_log("Motores pesados encerrados (mantendo apenas Postgres e Streamlit).")

    def _run_internal(self) -> None:
        client = None
        try:
            client = self._docker_client_factory()

            # Step 1: Wake heavy engines in dependency order
            self._set_step(1, "Subindo motores (SeaweedFS, Kafka, Spark)")
            self._start_and_wait_healthy(client, ("ps-seaweedfs", "ps-kafka"))
            self._run_optional_init_container(client, "ps-seaweedfs-init")
            self._run_optional_init_container(client, "ps-kafka-init")
            self._start_and_wait_healthy(client, ("ps-spark-master",))
            self._start_and_wait_healthy(client, ("ps-spark-worker",))

            # Step 2: Run Playwright / Mock collector
            self._set_step(2, "Coletando preços da Wishlist")
            self._run_collector_container(client)

            # Steps 3-5: PySpark Medallion pipeline
            for offset, (job_key, label, job_path) in enumerate(SPARK_JOBS, start=3):
                self._set_step(offset, label)
                self._run_spark_job(client, job_key, job_path)

            # Step 6: Telegram alerts (in-process)
            self._set_step(6, "Avaliando alertas Telegram (24h)")
            summary = self._alert_dispatcher()
            self._append_log(f"Resumo de alertas: {summary}")

            with self._lock:
                self._alert_summary = summary
                self._status = "success"
                self._step_label = "Pipeline concluído com sucesso"
                self._finished_at = datetime.now(timezone.utc)
        except Exception as exc:
            self._append_log(f"ERRO: {exc}")
            with self._lock:
                self._status = "error"
                self._error_message = str(exc)
                self._step_label = "Falha na execução do pipeline"
                self._finished_at = datetime.now(timezone.utc)
        finally:
            if client is not None:
                try:
                    self._stop_heavy_containers(client)
                finally:
                    try:
                        client.close()
                    except Exception:
                        pass
