"""Unit tests for the Streamlit one-click ephemeral PipelineRunner."""

from __future__ import annotations

import os
import threading
import unittest
from unittest import mock

from app.pipeline_runner import PipelineRunner, STOP_HEAVY_CONTAINERS


class _FakeContainer:
    def __init__(self, name: str, initial_status: str = "exited", is_init: bool = False):
        self.id = f"id-{name}"
        self.name = name
        self.status = initial_status
        self.is_init = is_init
        self.started_count = 0
        self.stopped_count = 0
        self.removed = False
        self.attrs = {
            "State": {
                "Status": initial_status,
                "Health": None if is_init else {"Status": "healthy" if initial_status == "running" else "starting"},
            }
        }

    def start(self) -> None:
        self.started_count += 1
        self.status = "running"
        self.attrs["State"]["Status"] = "running"
        if not self.is_init:
            self.attrs["State"]["Health"] = {"Status": "healthy"}

    def stop(self, timeout: int = 15) -> None:
        self.stopped_count += 1
        self.status = "exited"
        self.attrs["State"]["Status"] = "exited"

    def reload(self) -> None:
        return None

    def wait(self, timeout: int | None = None) -> dict[str, int]:
        if self.is_init:
            self.status = "exited"
        return {"StatusCode": 0}

    def logs(self, stream: bool = True, follow: bool = True):
        return [b"[INFO] collected 3 items\n"]

    def remove(self, force: bool = True) -> None:
        self.removed = True


class _FakeDockerClient:
    def __init__(self, fail_spark_job: str | None = None):
        self.containers_map = {
            "ps-seaweedfs": _FakeContainer("ps-seaweedfs"),
            "ps-kafka": _FakeContainer("ps-kafka"),
            "ps-spark-master": _FakeContainer("ps-spark-master"),
            "ps-spark-worker": _FakeContainer("ps-spark-worker"),
            "ps-seaweedfs-init": _FakeContainer("ps-seaweedfs-init", is_init=True),
            "ps-kafka-init": _FakeContainer("ps-kafka-init", is_init=True),
        }
        self.collector_container = _FakeContainer("ephemeral-collector", initial_status="running")
        self.exec_commands: list[list[str]] = []
        self._exec_counter = 0
        self._exec_exit_codes: dict[str, int] = {}
        self.fail_spark_job = fail_spark_job
        self.closed = False

        self.containers = mock.MagicMock()
        self.containers.get.side_effect = self._get_container
        self.containers.run.side_effect = self._run_collector

        self.api = mock.MagicMock()
        self.api.exec_create.side_effect = self._exec_create
        self.api.exec_start.side_effect = self._exec_start
        self.api.exec_inspect.side_effect = self._exec_inspect

    def _get_container(self, name: str) -> _FakeContainer:
        if name not in self.containers_map:
            raise KeyError(name)
        return self.containers_map[name]

    def _run_collector(self, **kwargs) -> _FakeContainer:
        return self.collector_container

    def _exec_create(self, container_id: str, cmd: list[str], stdout: bool = True, stderr: bool = True):
        self._exec_counter += 1
        exec_id = f"exec-{self._exec_counter}"
        self.exec_commands.append(cmd)
        exit_code = 1 if (self.fail_spark_job and any(self.fail_spark_job in c for c in cmd)) else 0
        self._exec_exit_codes[exec_id] = exit_code
        return {"Id": exec_id}

    def _exec_start(self, exec_id: str, stream: bool = True):
        return [b"[OK] Spark stage finished\n"]

    def _exec_inspect(self, exec_id: str) -> dict[str, int]:
        return {"ExitCode": self._exec_exit_codes[exec_id]}

    def close(self) -> None:
        self.closed = True


class TestPipelineRunner(unittest.TestCase):
    def test_full_ephemeral_run_succeeds_and_stops_heavy_containers(self) -> None:
        fake_client = _FakeDockerClient()
        alert_summary = {"evaluated": 3, "sent": 1, "dry_run": 0, "suppressed": 0, "failed": 0, "not_eligible": 2}

        runner = PipelineRunner(
            docker_client_factory=lambda: fake_client,
            alert_dispatcher=lambda: alert_summary,
            sleep_fn=lambda _: None,
        )

        snap = runner.run_sync()

        self.assertEqual(snap.status, "success")
        self.assertEqual(snap.progress, 1.0)
        self.assertEqual(snap.alert_summary, alert_summary)
        self.assertTrue(fake_client.collector_container.removed)
        self.assertEqual(len(fake_client.exec_commands), 3)
        self.assertIn("/opt/spark/jobs/kafka_to_bronze.py", fake_client.exec_commands[0])
        self.assertIn("/opt/spark/jobs/bronze_to_silver.py", fake_client.exec_commands[1])
        self.assertIn("/opt/spark/jobs/silver_to_gold.py", fake_client.exec_commands[2])

        # Every heavy container was started and then stopped in finally
        for name in STOP_HEAVY_CONTAINERS:
            c = fake_client.containers_map[name]
            self.assertEqual(c.started_count, 1)
            self.assertEqual(c.stopped_count, 1)
            self.assertEqual(c.status, "exited")
        self.assertTrue(fake_client.closed)

    def test_failure_still_stops_heavy_containers_to_free_ram(self) -> None:
        fake_client = _FakeDockerClient(fail_spark_job="bronze_to_silver.py")
        alert_called = False

        def _alert_fn():
            nonlocal alert_called
            alert_called = True
            return {}

        runner = PipelineRunner(
            docker_client_factory=lambda: fake_client,
            alert_dispatcher=_alert_fn,
            sleep_fn=lambda _: None,
        )

        snap = runner.run_sync()

        self.assertEqual(snap.status, "error")
        self.assertIn("bronze_to_silver", snap.error_message or "")
        self.assertFalse(alert_called)
        for name in STOP_HEAVY_CONTAINERS:
            self.assertEqual(fake_client.containers_map[name].stopped_count, 1)
        self.assertTrue(fake_client.closed)

    def test_ephemeral_auto_stop_false_keeps_containers_running(self) -> None:
        fake_client = _FakeDockerClient()
        runner = PipelineRunner(
            docker_client_factory=lambda: fake_client,
            alert_dispatcher=lambda: {"sent": 0},
            sleep_fn=lambda _: None,
        )

        with mock.patch.dict(os.environ, {"EPHEMERAL_AUTO_STOP": "false"}):
            snap = runner.run_sync()

        self.assertEqual(snap.status, "success")
        for name in STOP_HEAVY_CONTAINERS:
            self.assertEqual(fake_client.containers_map[name].stopped_count, 0)

    def test_start_background_prevents_concurrent_runs(self) -> None:
        gate = threading.Event()
        fake_client = _FakeDockerClient()

        def _blocking_alerts():
            gate.wait(timeout=3)
            return {"sent": 0}

        runner = PipelineRunner(
            docker_client_factory=lambda: fake_client,
            alert_dispatcher=_blocking_alerts,
            sleep_fn=lambda _: None,
        )

        first = runner.start_background()
        second = runner.start_background()
        self.assertTrue(first)
        self.assertFalse(second)

        gate.set()
        for _ in range(50):
            if not runner.is_running:
                break
            threading.Event().wait(0.02)
        self.assertEqual(runner.get_snapshot().status, "success")


if __name__ == "__main__":
    unittest.main()
