"""Unit tests for Etapa 5 Airflow DAG topology and Docker task runners."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

DAG_FILE = (
    Path(__file__).resolve().parent.parent
    / "airflow"
    / "dags"
    / "price_monitor_pipeline.py"
)


def _load_dag_module():
    spec = importlib.util.spec_from_file_location("price_monitor_pipeline", DAG_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeOperator:
    def __init__(self, task_id: str, python_callable, op_kwargs=None):
        self.task_id = task_id
        self.python_callable = python_callable
        self.op_kwargs = op_kwargs or {}
        self.downstream: list[str] = []

    def __rshift__(self, other: "_FakeOperator") -> "_FakeOperator":
        self.downstream.append(other.task_id)
        return other


class _FakeDAG:
    def __init__(self, dag_id: str, **kwargs):
        self.dag_id = dag_id
        self.kwargs = kwargs
        self.tasks: list[_FakeOperator] = []

    def __enter__(self) -> "_FakeDAG":
        return self

    def __exit__(self, *args):
        return False


class TestAirflowPipelineDag(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_dag_module()

    def test_build_dag_topology_and_schedule(self) -> None:
        created_tasks: list[_FakeOperator] = []

        def _capture_operator(*args, **kwargs):
            op = _FakeOperator(*args, **kwargs)
            created_tasks.append(op)
            return op

        fake_airflow = types.ModuleType("airflow")
        fake_airflow.DAG = _FakeDAG  # type: ignore[attr-defined]
        fake_operators = types.ModuleType("airflow.operators")
        fake_python_op = types.ModuleType("airflow.operators.python")
        fake_python_op.PythonOperator = _capture_operator  # type: ignore[attr-defined]

        with mock.patch.dict(
            sys.modules,
            {
                "airflow": fake_airflow,
                "airflow.operators": fake_operators,
                "airflow.operators.python": fake_python_op,
            },
        ):
            dag = self.mod.build_dag()

        self.assertEqual(dag.dag_id, "price_monitor_medallion_pipeline")
        self.assertEqual(dag.kwargs["schedule"], "0 */6 * * *")
        self.assertFalse(dag.kwargs["catchup"])
        self.assertEqual(dag.kwargs["max_active_runs"], 1)

        task_ids = tuple(t.task_id for t in created_tasks)
        self.assertEqual(task_ids, self.mod.TASK_PIPELINE_ORDER)

        edges = {t.task_id: t.downstream for t in created_tasks}
        self.assertEqual(
            edges,
            {
                "collect_wishlist_prices": ["kafka_to_bronze"],
                "kafka_to_bronze": ["bronze_to_silver"],
                "bronze_to_silver": ["silver_to_gold"],
                "silver_to_gold": ["dispatch_telegram_alerts"],
                "dispatch_telegram_alerts": [],
            },
        )

    def test_build_collector_env_validates_scraper_mode(self) -> None:
        env = self.mod.build_collector_env("playwright")
        self.assertEqual(env["SCRAPER_MODE"], "playwright")
        self.assertEqual(env["KAFKA_RAW_TOPIC"], "ecommerce.prices.raw")

        with self.assertRaises(ValueError):
            self.mod.build_collector_env("invalid_mode")

    def test_run_collector_task_supports_skip_collect(self) -> None:
        dag_run = types.SimpleNamespace(conf={"skip_collect": True})
        result = self.mod.run_collector_task(dag_run=dag_run)
        self.assertEqual(result, {"skipped": True})

    def test_run_collector_task_cleans_up_container_on_success_and_failure(self) -> None:
        fake_container = mock.MagicMock()
        fake_container.logs.return_value = [b"[INFO] collected 2 items\n"]
        fake_container.wait.return_value = {"StatusCode": 0}

        fake_client = mock.MagicMock()
        fake_client.containers.run.return_value = fake_container

        with mock.patch.object(self.mod, "_get_docker_client", return_value=fake_client):
            dag_run = types.SimpleNamespace(conf={"scraper_mode": "mock"})
            res = self.mod.run_collector_task(dag_run=dag_run)

        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["scraper_mode"], "mock")
        fake_container.remove.assert_called_once_with(force=True)
        fake_client.close.assert_called_once()

        # Failure path still cleans up container
        fake_container.reset_mock()
        fake_client.reset_mock()
        fake_container.wait.return_value = {"StatusCode": 1}
        with mock.patch.object(self.mod, "_get_docker_client", return_value=fake_client):
            with self.assertRaises(RuntimeError):
                self.mod.run_collector_task()
        fake_container.remove.assert_called_once_with(force=True)

    def test_run_spark_job_task_executes_spark_submit_and_checks_exit_code(self) -> None:
        fake_container = mock.MagicMock(id="spark-container-123")
        fake_client = mock.MagicMock()
        fake_client.containers.get.return_value = fake_container
        fake_client.api.exec_create.return_value = {"Id": "exec-42"}
        fake_client.api.exec_start.return_value = [b"=== SILVER TO GOLD FINISHED ===\n"]
        fake_client.api.exec_inspect.return_value = {"ExitCode": 0}

        with mock.patch.object(self.mod, "_get_docker_client", return_value=fake_client):
            res = self.mod.run_spark_job_task("silver_to_gold")

        self.assertEqual(res["exit_code"], 0)
        fake_client.api.exec_create.assert_called_once_with(
            "spark-container-123",
            cmd=[
                "/opt/spark/bin/spark-submit",
                "--master",
                "spark://spark-master:7077",
                "/opt/spark/jobs/silver_to_gold.py",
            ],
            stdout=True,
            stderr=True,
        )

        # Non-zero exit code raises RuntimeError
        fake_client.api.exec_inspect.return_value = {"ExitCode": 2}
        with mock.patch.object(self.mod, "_get_docker_client", return_value=fake_client):
            with self.assertRaises(RuntimeError):
                self.mod.run_spark_job_task("bronze_to_silver")


if __name__ == "__main__":
    unittest.main()
