import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from tornado.testing import AsyncHTTPTestCase, gen_test
from tornado.web import Application
from tornado.websocket import websocket_connect

from norfab.clients.nfweb.config import NFWebFooterConfig
from norfab.clients.nfweb.jobs import JobsApplication
from norfab.clients.nfweb.monitoring.application import MonitoringApplication
from norfab.clients.nfweb.monitoring.models import (
    MonitoringComponent,
    MonitoringSnapshot,
    MonitoringWorkerDatabaseStats,
)
from norfab.clients.nfweb.monitoring.web import MonitoringBroadcaster
from norfab.clients.nfweb.server import make_nfweb_application
from norfab.clients.nfweb.topology.application import TopologyApplication
from norfab.clients.nfweb.topology.history import TopologyHistoryStore
from norfab.clients.nfweb.topology.models import (
    TopologyCollectionEvent,
    TopologyLogEntry,
    TopologySnapshot,
)
from norfab.clients.nfweb.topology.web import (
    TopologySnapshotBroadcaster,
    TopologyWebSocket,
)


class FakeCollector:
    def __init__(self, snapshot: TopologySnapshot) -> None:
        self.snapshot = snapshot
        self.last_error = None
        self.collecting = False
        self.force_values: list[bool] = []
        self.selected_devices = ["r1"]

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "collector_running": True,
            "snapshot_count": 1,
        }

    async def collect(self, force: bool = False) -> TopologySnapshot:
        self.force_values.append(force)
        return self.snapshot

    async def device_inventory(self) -> dict[str, Any]:
        return {
            "devices": [
                {"name": "r1", "sources": ["nornir"]},
                {"name": "r2", "sources": ["nornir"]},
            ],
            "selected": self.selected_devices,
            "errors": [],
        }

    async def select_devices(self, devices: list[str]) -> TopologySnapshot | None:
        self.selected_devices = devices
        return self.snapshot if devices else None


class FakeMonitoringCollector:
    def __init__(self, snapshot: MonitoringSnapshot) -> None:
        self.latest = snapshot
        self.history = [snapshot]
        self.collecting = False
        self.collect_count = 0

    def health(self) -> dict[str, Any]:
        return {"status": "ok", "collector_running": True, "sample_count": 1}

    async def collect(self) -> MonitoringSnapshot:
        self.collect_count += 1
        return self.latest

    def worker_database_stats(self, worker_name: str) -> MonitoringWorkerDatabaseStats:
        if worker_name != "nornir-worker-1":
            raise LookupError(f"worker '{worker_name}' is not in the latest sample")
        return MonitoringWorkerDatabaseStats(
            worker=worker_name,
            service="nornir",
            returned_jobs=7,
            jobs_by_status={"COMPLETED": 6, "PENDING": 1},
            jobs_by_task={"cli": 5, "parse": 2},
        )


class TestNFWebApplication(AsyncHTTPTestCase):
    def setUp(self) -> None:
        self._temporary_directory = TemporaryDirectory(prefix="nfweb-test-")
        self.temporary_directory = Path(self._temporary_directory.name)
        self.static_path = self.temporary_directory / "static"
        self.static_path.mkdir()
        (self.static_path / "index.html").write_text("<h1>NFWeb</h1>", encoding="utf-8")
        self.topology_history = TopologyHistoryStore(
            self.temporary_directory / "nfweb.sqlite"
        )
        self.snapshot = TopologySnapshot(
            collected_at=datetime.now(timezone.utc),
            status="empty",
            devices=["r1"],
            events=[
                TopologyCollectionEvent(
                    service="nornir",
                    task="parse_ttp",
                    message="collection started",
                )
            ],
        )
        self.topology_history.insert(self.snapshot)
        self.collector = FakeCollector(self.snapshot)
        self.monitoring_snapshot = MonitoringSnapshot(
            status="complete",
            broker=MonitoringComponent(
                id="broker",
                name="NFPBroker",
                role="broker",
                status="active",
            ),
            client=MonitoringComponent(
                id="client:nfweb",
                name="nfweb",
                role="client",
                status="active",
            ),
            workers=[
                MonitoringComponent(
                    id="worker:nornir-worker-1",
                    name="nornir-worker-1",
                    role="worker",
                    service="nornir",
                    status="alive",
                )
            ],
        )
        self.monitoring_collector = FakeMonitoringCollector(self.monitoring_snapshot)
        super().setUp()

    def get_app(self) -> Application:
        self.topology_broadcaster = TopologySnapshotBroadcaster()
        topology = TopologyApplication(
            self.collector,
            self.topology_history,
            self.topology_broadcaster,
        )
        monitoring = MonitoringApplication(
            self.monitoring_collector,
            MonitoringBroadcaster(),
        )
        return make_nfweb_application(
            [topology, monitoring],
            static_path=self.static_path,
            footer=NFWebFooterConfig(
                message="Test fabric",
                fastapi_url="http://127.0.0.1:8000/docs",
            ),
        )

    def tearDown(self) -> None:
        super().tearDown()
        self.topology_history.close()
        self._temporary_directory.cleanup()

    @gen_test
    async def test_topology_websocket_publishes_progress_before_next_snapshot(
        self,
    ) -> None:
        connection = await websocket_connect(
            self.get_url("/api/v1/topology/stream").replace("http:", "ws:", 1)
        )
        try:
            initial = json.loads(await connection.read_message())
            assert initial["type"] == "snapshot"
            entry = TopologyLogEntry(
                id="pending:event:0",
                snapshot_id="pending",
                collected_at=datetime.now(timezone.utc),
                kind="event",
                service="nornir",
                message="collecting CLI output",
                severity="INFO",
            )
            await self.topology_broadcaster.publish_log(entry)
            progress = json.loads(await connection.read_message())
            assert progress["type"] == "log"
            assert progress["data"]["id"] == entry.id
            assert progress["data"]["message"] == entry.message
            assert self.topology_history.count() == 1
        finally:
            connection.close()

    def test_health_route(self) -> None:
        health = self.fetch("/api/v1/health")

        assert health.code == 200
        assert (
            json.loads(health.body)["applications"]["topology"]["collector_running"]
            is True
        )

    def test_config_route_exposes_only_shared_footer_settings(self) -> None:
        response = self.fetch("/api/v1/config")

        assert response.code == 200
        config = json.loads(response.body)
        assert config == {
            "footer": {
                "message": "Test fabric",
                "fastapi_url": "http://127.0.0.1:8000/docs",
                "docs_url": "https://docs.norfablabs.com/",
                "github_url": "https://github.com/norfablabs/NORFAB",
            }
        }

    def test_no_arbitrary_job_route_exists(self) -> None:
        response = self.fetch("/api/v1/job/run", method="POST", body=b"{}")

        assert response.code == 405

    def test_refresh_route_forces_collection(self) -> None:
        response = self.fetch(
            "/api/v1/topology/refresh",
            method="POST",
            body=b"",
        )

        assert response.code == 200
        assert json.loads(response.body)["snapshot_id"] == self.snapshot.snapshot_id
        assert self.collector.force_values == [True]

    def test_refresh_route_accepts_cross_origin_request(self) -> None:
        response = self.fetch(
            "/api/v1/topology/refresh",
            method="POST",
            headers={"Origin": "http://example.com"},
            body=b"",
        )

        assert response.code == 200
        assert self.collector.force_values == [True]

    def test_api_accepts_remote_interface_host_header(self) -> None:
        response = self.fetch(
            "/api/v1/health",
            headers={"Host": "192.0.2.10:9005"},
        )

        assert response.code == 200

    def test_refresh_accepts_without_origin_or_request_marker(self) -> None:
        response = self.fetch(
            "/api/v1/topology/refresh",
            method="POST",
            headers={"Host": "192.0.2.10:9005"},
            body=b"",
        )

        assert response.code == 200
        assert self.collector.force_values == [True]

    def test_devices_route_returns_nornir_inventory(self) -> None:
        response = self.fetch("/api/v1/topology/devices")

        assert response.code == 200
        assert json.loads(response.body)["devices"][0] == {
            "name": "r1",
            "sources": ["nornir"],
        }

    def test_logs_route_returns_active_scope_events(self) -> None:
        response = self.fetch("/api/v1/topology/logs")

        assert response.code == 200
        log = json.loads(response.body)[0]
        assert log["message"] == "collection started"
        assert log["snapshot_id"] == self.snapshot.snapshot_id

    def test_history_route_returns_timestamped_snapshots(self) -> None:
        response = self.fetch("/api/v1/topology/history")

        assert response.code == 200
        history = json.loads(response.body)
        assert history == [
            {
                "snapshot_id": self.snapshot.snapshot_id,
                "collected_at": self.snapshot.collected_at.isoformat().replace(
                    "+00:00", "Z"
                ),
            }
        ]

    def test_monitoring_routes_return_memory_samples_and_refresh(self) -> None:
        latest = self.fetch("/api/v1/monitoring/snapshot")
        history = self.fetch("/api/v1/monitoring/history")
        refresh = self.fetch(
            "/api/v1/monitoring/refresh",
            method="POST",
            body=b"",
        )

        assert latest.code == 200
        assert json.loads(latest.body)["broker"]["status"] == "active"
        assert len(json.loads(history.body)) == 1
        assert refresh.code == 200
        assert self.monitoring_collector.collect_count == 1

    def test_monitoring_refresh_coalesces_with_active_collection(self) -> None:
        self.monitoring_collector.collecting = True

        response = self.fetch(
            "/api/v1/monitoring/refresh",
            method="POST",
            body=b"",
        )

        assert response.code == 200
        assert response.headers["X-NFWeb-Monitoring-Refresh"] == "coalesced"
        assert json.loads(response.body)["broker"]["status"] == "active"
        assert self.monitoring_collector.collect_count == 0

    def test_monitoring_worker_database_route_returns_selected_worker_stats(
        self,
    ) -> None:
        response = self.fetch("/api/v1/monitoring/workers/nornir-worker-1/database")

        assert response.code == 200
        statistics = json.loads(response.body)
        assert statistics["worker"] == "nornir-worker-1"
        assert statistics["returned_jobs"] == 7
        assert statistics["jobs_by_status"] == {"COMPLETED": 6, "PENDING": 1}

    def test_monitoring_worker_database_route_rejects_unknown_worker(self) -> None:
        response = self.fetch("/api/v1/monitoring/workers/missing/database")

        assert response.code == 404

    def test_selection_route_applies_scope(self) -> None:
        response = self.fetch(
            "/api/v1/topology/selection",
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"devices": ["r2"]}),
        )

        assert response.code == 200
        assert json.loads(response.body)["selected"] == ["r2"]
        assert self.collector.selected_devices == ["r2"]

    def test_refresh_requires_selected_devices(self) -> None:
        self.collector.selected_devices = []

        response = self.fetch(
            "/api/v1/topology/refresh",
            method="POST",
            body=b"",
        )

        assert response.code == 400
        assert self.collector.force_values == []

    def test_packaged_index_is_served_with_browser_policy(self) -> None:
        response = self.fetch("/")

        assert response.code == 200
        assert response.body == b"<h1>NFWeb</h1>"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert "connect-src 'self'" in response.headers["Content-Security-Policy"]
        assert (
            f"ws://{response.effective_url.removeprefix('http://').rstrip('/')}"
            in response.headers["Content-Security-Policy"]
        )
        assert " ws:;" not in response.headers["Content-Security-Policy"]


class JobReplies:
    def __init__(self) -> None:
        self.registry = {
            "status": "200",
            "results": [
                {"name": "nornir-a", "service": "nornir"},
                {"name": "dummy-a", "service": "dummy"},
                {"name": "dummy-b", "service": "dummy"},
                {"name": "", "service": ""},
            ],
        }
        self.discovery_calls: list[tuple[str, str, dict[str, Any]]] = []
        self.job_calls: list[dict[str, Any]] = []
        self.replies: dict[str, Any] = {}

    def mmi(self, service: str, task: str, **options: Any) -> dict[str, Any]:
        self.discovery_calls.append((service, task, options))
        return self.registry

    def run_job(self, **request: Any) -> dict[str, Any]:
        self.job_calls.append(request)
        return self.replies[request["service"]]


class TestNFWebJobs(AsyncHTTPTestCase):
    def get_app(self) -> Application:
        self.client = JobReplies()
        return make_nfweb_application([JobsApplication(self.client, timeout=7)])

    def test_services_lists_unique_discovered_services_without_worker_jobs(
        self,
    ) -> None:
        response = self.fetch("/api/v1/jobs/services")

        assert response.code == 200
        assert json.loads(response.body) == ["dummy", "nornir"]
        assert self.client.discovery_calls == [
            (
                "mmi.service.broker",
                "show_workers",
                {"kwargs": {"service": "all"}, "timeout": 7},
            )
        ]
        assert self.client.job_calls == []

    def test_list_orders_and_bounds_rows_across_services_with_a_missing_worker(
        self,
    ) -> None:
        older_rows = [
            {"uuid": f"older-{index}", "received_timestamp": "Mon Nov 30 23:59:59 2026"}
            for index in range(100)
        ]
        newest = {"uuid": "newest", "received_timestamp": "Tue Dec  1 00:00:00 2026"}
        self.client.replies = {
            "dummy": {"dummy-a": {"result": older_rows}},
            "nornir": {"nornir-a": {"result": [newest]}},
        }

        response = self.fetch(
            "/api/v1/jobs?service=nornir&service=dummy&status=Pending&task=cli"
        )

        assert response.code == 200
        results = json.loads(response.body)
        assert results["missing"] == ["dummy-b"]
        assert len(results["rows"]) == 100
        assert results["rows"][0] == newest
        assert {row["uuid"] for row in results["rows"][1:]} <= {
            row["uuid"] for row in older_rows
        }
        assert self.client.job_calls == [
            {
                "service": service,
                "workers": "all",
                "task": "job_list",
                "kwargs": {
                    "last": 100,
                    "pending": True,
                    "completed": False,
                    "task": "cli",
                },
                "timeout": 7,
            }
            for service in ("dummy", "nornir")
        ]

    def test_uuid_lookup_takes_precedence_over_task_and_status(self) -> None:
        self.client.replies["all"] = {
            worker: {"result": []} for worker in ("dummy-a", "dummy-b", "nornir-a")
        }

        response = self.fetch("/api/v1/jobs?uuid=job-1&status=Invalid&task=cli")

        assert response.code == 200
        assert json.loads(response.body) == {"rows": [], "missing": []}
        assert self.client.job_calls == [
            {
                "service": "all",
                "workers": "all",
                "task": "job_list",
                "kwargs": {"last": 100, "uuid": "job-1"},
                "timeout": 7,
            }
        ]

    def test_detail_targets_one_worker_and_preserves_its_stored_result(self) -> None:
        detail = {
            "uuid": "job-1",
            "task": "cli",
            "status": "FAILED",
            "client_address": "test-client",
            "received_timestamp": "Tue Dec  1 00:00:00 2026",
            "started_timestamp": "Tue Dec  1 00:00:00 2026",
            "completed_timestamp": "Tue Dec  1 00:00:01 2026",
            "result_data": {"values": [False, 0, None]},
        }
        self.client.replies["dummy"] = {
            "dummy-a": {"result": {"uuid": "job-1", "result_data": "other worker"}},
            "dummy-b": {"result": {**detail, "args": ["internal"], "job_events": []}},
        }

        response = self.fetch(
            "/api/v1/jobs/detail?service=dummy&worker=dummy-b&uuid=job-1"
        )

        assert response.code == 200
        assert json.loads(response.body) == detail
        assert self.client.discovery_calls == []
        assert self.client.job_calls == [
            {
                "service": "dummy",
                "workers": ["dummy-b"],
                "task": "job_details",
                "kwargs": {"uuid": "job-1", "result": True, "events": False},
                "timeout": 7,
            }
        ]

    def test_jobs_requires_a_loopback_host_header(self) -> None:
        for path in ("/api/v1/jobs", "/api/v1/jobs/services", "/api/v1/jobs/detail"):
            with self.subTest(path=path):
                response = self.fetch(path, headers={"Host": "nfweb.example"})
                assert response.code == 403
                assert json.loads(response.body) == {"error": "Open Jobs on localhost."}
        assert self.client.discovery_calls == []
        assert self.client.job_calls == []


class TestNFWebServerRuntime:
    def test_application_requires_built_frontend(self, tmp_path: Path) -> None:
        class EmptyApplication:
            name = "empty"

            def routes(self) -> list[Any]:
                return []

            def health(self) -> dict[str, str]:
                return {"status": "ok"}

        with pytest.raises(FileNotFoundError, match="frontend is not built"):
            make_nfweb_application([EmptyApplication()], static_path=tmp_path)

    def test_websocket_accepts_any_origin(self) -> None:
        assert TopologyWebSocket.check_origin(object(), "http://example.com") is True
