import json
import socket
from collections.abc import Iterator
from concurrent import futures
from pathlib import Path
from typing import Any

import grpc
import ladybug
import pytest
from pygnmi.spec.v080 import gnmi_pb2, gnmi_pb2_grpc

from norfab.core.client import NFPClient
from norfab.core.nfapi import NorFab

NssService = tuple[NorFab, NFPClient, Path]

YANG = """
module nss-test {
  yang-version 1.1;
  namespace "urn:nss-test";
  prefix nt;
  revision 2026-01-01;
  container interfaces {
    list interface {
      key "name slot";
      leaf name { type string; }
      leaf slot { type uint8; }
      container config {
        leaf description { type string; }
        leaf mtu { type uint16; }
        choice addressing {
          case static {
            leaf address { type string; }
            container static-settings { leaf gateway { type string; } }
          }
          case automatic {
            leaf dhcp { type boolean; }
          }
        }
      }
      container state {
        config false;
        leaf status { type string; }
      }
    }
  }
}
"""


class GnmiFixture(gnmi_pb2_grpc.gNMIServicer):
    def __init__(self) -> None:
        self.data = "{}"

    def Capabilities(self, request: Any, context: Any) -> Any:
        return gnmi_pb2.CapabilityResponse(supported_encodings=[gnmi_pb2.JSON_IETF])

    def Get(self, request: Any, context: Any) -> Any:
        assert request.type == gnmi_pb2.GetRequest.CONFIG
        assert request.encoding == gnmi_pb2.JSON_IETF
        return gnmi_pb2.GetResponse(
            notification=[
                gnmi_pb2.Notification(
                    update=[
                        gnmi_pb2.Update(
                            val=gnmi_pb2.TypedValue(json_ietf_val=self.data.encode())
                        )
                    ]
                )
            ]
        )


@pytest.fixture
def gnmi_server() -> Iterator[tuple[GnmiFixture, int]]:
    service = GnmiFixture()
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    gnmi_pb2_grpc.add_gNMIServicer_to_server(service, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        yield service, port
    finally:
        server.stop(0).wait()


@pytest.fixture
def nss_service(
    tmp_path: Path, gnmi_server: tuple[GnmiFixture, int]
) -> Iterator[NssService]:
    module = tmp_path / "nss-test@2026-01-01.yang"
    module.write_text(YANG, encoding="utf-8")
    manifest = tmp_path / "yang-library.json"
    manifest.write_text(
        json.dumps(
            {
                "ietf-yang-library:modules-state": {
                    "module-set-id": "nss-test",
                    "module": [
                        {
                            "name": "nss-test",
                            "revision": "2026-01-01",
                            "namespace": "urn:nss-test",
                            "conformance-type": "implement",
                        }
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "graph.db"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    inventory = {
        "broker": {"endpoint": f"tcp://127.0.0.1:{port}", "zmq_auth": False},
        "topology": {"broker": True, "workers": ["nss-worker-1", "nornir-worker-1"]},
        "workers": {
            "nornir-worker-1": [
                {
                    "service": "nornir",
                    "hosts": {
                        "spine": {
                            "hostname": "127.0.0.1",
                            "username": "admin",
                            "password": "admin",
                            "connection_options": {
                                "pygnmi": {
                                    "port": gnmi_server[1],
                                    "extras": {"insecure": True, "gnmi_timeout": 5},
                                }
                            },
                        }
                    },
                }
            ],
            "nss-worker-1": [
                {
                    "service": "nss",
                    "yang_library": str(manifest),
                    "yang_module_paths": [str(tmp_path)],
                    "database_path": str(db_path),
                }
            ],
        },
    }
    nf = NorFab(inventory_data=inventory, base_dir=str(tmp_path))
    try:
        nf.start()
        yield nf, nf.make_client(), db_path
    finally:
        nf.destroy()


def payload(*entries: dict) -> str:
    return json.dumps({"nss-test:interfaces": {"interface": list(entries)}})


def records(path: Path) -> list[Any]:
    with (
        ladybug.Database(str(path), read_only=True) as db,
        ladybug.Connection(db) as conn,
    ):
        return list(conn.execute("MATCH (n:Node) RETURN n.root, n.path, n.properties"))


class TestNssSyncFrom:
    def test_recursive_merge_and_case_switch(
        self, nss_service: NssService, gnmi_server: tuple[GnmiFixture, int]
    ) -> None:
        nf, client, db_path = nss_service
        initial = payload(
            {
                "name": "Ethernet2",
                "slot": 1,
                "config": {
                    "description": "old",
                    "mtu": 9000,
                    "address": "192.0.2.1",
                    "static-settings": {"gateway": "192.0.2.254"},
                },
            },
            {"name": "Ethernet9", "slot": 1, "config": {"description": "keep"}},
        )
        update = payload(
            {
                "slot": 1,
                "name": "Ethernet2",
                "config": {"description": "new", "dhcp": True},
            }
        )
        for data in (initial, update):
            gnmi_server[0].data = data
            result = client.run_job("nss", "sync_from", kwargs={"devices": ["spine"]})
            assert result["nss-worker-1"]["failed"] is False, result
        nf.destroy()
        graph = records(db_path)
        properties = [json.loads(row[2]) for row in graph]
        config = next(
            item
            for item in properties
            if item.get("{urn:nss-test}description") == "new"
        )
        assert config["{urn:nss-test}mtu"] == 9000
        assert config["{urn:nss-test}dhcp"] is True
        assert "{urn:nss-test}address" not in config
        assert not any("gateway" in row[2] for row in graph)
        assert any(
            item.get("{urn:nss-test}description") == "keep" for item in properties
        )

    def test_missing_device_does_not_block_successful_device(
        self, nss_service: NssService, gnmi_server: tuple[GnmiFixture, int]
    ) -> None:
        nf, client, db_path = nss_service
        gnmi_server[0].data = payload(
            {"name": "Ethernet2", "slot": 1, "config": {"mtu": 1500}}
        )
        result = client.run_job(
            "nss", "sync_from", kwargs={"devices": ["spine", "missing"]}
        )["nss-worker-1"]
        assert result["failed"] is True, result
        assert result["result"]["spine"]["status"] == "completed", result
        assert result["result"]["missing"]["status"] == "failed", result
        nf.destroy()
        assert any(
            json.loads(row[2]).get("{urn:nss-test}mtu") == 1500
            for row in records(db_path)
        )

    def test_restart_and_changed_model(
        self, nss_service: NssService, gnmi_server: tuple[GnmiFixture, int]
    ) -> None:
        nf, client, db_path = nss_service
        initial = payload({"name": "Ethernet2", "slot": 1, "config": {"mtu": 1500}})
        gnmi_server[0].data = initial
        result = client.run_job("nss", "sync_from", kwargs={"devices": ["spine"]})
        assert result["nss-worker-1"]["failed"] is False, result
        inventory = nf.inventory_data
        nf.destroy()

        restarted = NorFab(inventory_data=inventory, base_dir=str(db_path.parent))
        try:
            restarted.start()
            update = payload(
                {"name": "Ethernet2", "slot": 1, "config": {"description": "kept"}}
            )
            gnmi_server[0].data = update
            result = restarted.make_client().run_job(
                "nss", "sync_from", kwargs={"devices": ["spine"]}
            )
            assert result["nss-worker-1"]["failed"] is False, result
        finally:
            restarted.destroy()

        module = db_path.parent / "nss-test@2026-01-01.yang"
        module.write_text(YANG + "\n// changed model contents\n", encoding="utf-8")
        changed = NorFab(inventory_data=inventory, base_dir=str(db_path.parent))
        try:
            changed.start()
            gnmi_server[0].data = initial
            result = changed.make_client().run_job(
                "nss", "sync_from", kwargs={"devices": ["spine"]}
            )
            assert result["nss-worker-1"]["failed"] is True, result
        finally:
            changed.destroy()

        graph = records(db_path)
        config = next(
            json.loads(row[2])
            for row in graph
            if json.loads(row[2]).get("{urn:nss-test}description") == "kept"
        )
        assert config["{urn:nss-test}mtu"] == 1500

    def test_invalid_state_and_missing_key_leave_graph_unchanged(
        self, nss_service: NssService, gnmi_server: tuple[GnmiFixture, int]
    ) -> None:
        nf, client, db_path = nss_service
        initial = payload({"name": "Ethernet2", "slot": 1, "config": {"mtu": 1500}})
        gnmi_server[0].data = initial
        result = client.run_job("nss", "sync_from", kwargs={"devices": ["spine"]})
        assert result["nss-worker-1"]["failed"] is False, result
        invalid = (
            payload({"name": "Ethernet2", "config": {"mtu": 9000}}),
            payload(
                {
                    "name": "Ethernet2",
                    "slot": 1,
                    "config": {"mtu": 9000},
                    "state": {"status": "UP"},
                }
            ),
        )
        for data in invalid:
            gnmi_server[0].data = data
            result = client.run_job("nss", "sync_from", kwargs={"devices": ["spine"]})
            assert result["nss-worker-1"]["failed"] is True, result
        nf.destroy()
        graph = records(db_path)
        assert any(json.loads(row[2]).get("{urn:nss-test}mtu") == 1500 for row in graph)
        assert not any(
            json.loads(row[2]).get("{urn:nss-test}mtu") == 9000 for row in graph
        )


class TestNssWorker:
    def test_inventory_and_version(
        self, nss_service: NssService, gnmi_server: tuple[GnmiFixture, int]
    ) -> None:
        _, client, _ = nss_service
        for task in ("get_inventory", "get_version"):
            result = client.run_job("nss", task)
            assert result["nss-worker-1"]["failed"] is False, result
            assert isinstance(result["nss-worker-1"]["result"], dict)
