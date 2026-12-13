import builtins
import json
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import grpc
import ladybug
import pytest
from picle import App
from pygnmi.spec.v080 import gnmi_pb2, gnmi_pb2_grpc

from norfab.clients.nfcli_shell.nfcli_shell_client import (
    NorFabShell,
    mount_shell_plugins,
)
from norfab.core.nfapi import NorFab


class GnmiServer(gnmi_pb2_grpc.gNMIServicer):
    def __init__(self) -> None:
        self.requests = []

    def Capabilities(
        self, request: gnmi_pb2.CapabilityRequest, context: grpc.ServicerContext
    ) -> gnmi_pb2.CapabilityResponse:
        return gnmi_pb2.CapabilityResponse(
            gNMI_version="0.10.0", supported_encodings=[gnmi_pb2.JSON_IETF]
        )

    def Get(
        self, request: gnmi_pb2.GetRequest, context: grpc.ServicerContext
    ) -> gnmi_pb2.GetResponse:
        self.requests.append(request)
        value = {"nss-test:system": {"config": {"hostname": "test-host"}}}
        return gnmi_pb2.GetResponse(
            notification=[
                gnmi_pb2.Notification(
                    update=[
                        gnmi_pb2.Update(
                            val=gnmi_pb2.TypedValue(
                                json_ietf_val=json.dumps(value).encode("utf-8")
                            )
                        )
                    ]
                )
            ]
        )


class TestNetworkStateShell:
    def test_sync_from_multiple_devices(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        module = tmp_path / "nss-test@2026-01-01.yang"
        module.write_text(
            """module nss-test {
              yang-version 1.1;
              namespace "urn:nss-test";
              prefix nt;
              revision 2026-01-01;
              container system { container config { leaf hostname { type string; } } }
            }""",
            encoding="utf-8",
        )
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
        service = GnmiServer()
        server = grpc.server(ThreadPoolExecutor(max_workers=2))
        gnmi_pb2_grpc.add_gNMIServicer_to_server(service, server)
        gnmi_port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            broker_port = listener.getsockname()[1]
        host = {
            "hostname": "127.0.0.1",
            "username": "test",
            "password": "test",
            "platform": "arista_eos",
            "connection_options": {
                "pygnmi": {"port": gnmi_port, "extras": {"insecure": True}}
            },
        }
        database = tmp_path / "graph.db"
        inventory = {
            "broker": {"endpoint": f"tcp://127.0.0.1:{broker_port}", "zmq_auth": False},
            "topology": {
                "broker": True,
                "workers": ["nss-worker-1", "nornir-worker-1"],
            },
            "workers": {
                "nss-worker-1": [
                    {
                        "service": "nss",
                        "yang_library": str(manifest),
                        "yang_module_paths": [str(tmp_path)],
                        "database_path": str(database),
                    }
                ],
                "nornir-worker-1": [
                    {
                        "service": "nornir",
                        "runner": {
                            "plugin": "RetryRunner",
                            "options": {
                                "num_workers": 2,
                                "num_connectors": 2,
                                "connect_retry": 0,
                                "task_retry": 0,
                            },
                        },
                        "hosts": {"ceos-spine-1": host, "ceos-spine-2": host},
                    }
                ],
            },
        }
        nf = NorFab(inventory_data=inventory, base_dir=str(tmp_path))
        previous_client = getattr(builtins, "NFCLIENT", None)
        try:
            nf.start()
            builtins.NFCLIENT = nf.make_client()
            shell = App(NorFabShell)
            mount_shell_plugins(shell, nf.inventory)
            shell.onecmd("network-state stop-ladybug-explorer workers nss-worker-1")
            output = capsys.readouterr().out
            assert "nss.ladybug_explorer_stop" in output, output
            assert "Ladybug Explorer is not running." in output, output

            shell.onecmd("network-state sync-from devices ceos-spine-1 ceos-spine-2")
            output = capsys.readouterr().out
            assert "ceos-spine-1" in output, output
            assert "ceos-spine-2" in output, output
            match = re.search(r"\b[0-9a-f]{32}\b", output)
            assert match, output
            job = builtins.NFCLIENT.job_db.get_job(match.group())
            assert job is not None
            assert job["kwargs"] == {"devices": ["ceos-spine-1", "ceos-spine-2"]}
            assert len(service.requests) == 2
            assert all(
                request.type == gnmi_pb2.GetRequest.CONFIG
                for request in service.requests
            )

            shell.onecmd(
                "network-state sync-from devices ceos-spine-1 "
                "workers nss-worker-1 timeout 47 nowait"
            )
            output = capsys.readouterr().out
            match = re.search(r"\b[0-9a-f]{32}\b", output)
            assert match, output
            job = builtins.NFCLIENT.job_db.get_job(match.group())
            assert job is not None
            assert job["service"] == "nss"
            assert job["task"] == "sync_from"
            assert job["kwargs"] == {"devices": ["ceos-spine-1"]}
            assert job["workers_requested"] == "nss-worker-1" or job[
                "workers_requested"
            ] == ["nss-worker-1"]
            assert job["timeout"] == 47

            deadline = time.monotonic() + 30
            while len(service.requests) < 3 and time.monotonic() < deadline:
                time.sleep(0.1)
            assert len(service.requests) == 3

            result = builtins.NFCLIENT.run_job(
                "nss",
                "sync_from",
                workers="nss-worker-1",
                kwargs={"devices": "ceos-spine-1"},
            )
            assert result["nss-worker-1"]["failed"] is False, result
            assert set(result["nss-worker-1"]["result"]) == {"ceos-spine-1"}
            assert len(service.requests) == 4
        finally:
            nf.destroy()
            server.stop(0).wait()
            if previous_client is None:
                del builtins.NFCLIENT
            else:
                builtins.NFCLIENT = previous_client
        with (
            ladybug.Database(str(database), read_only=True) as db,
            ladybug.Connection(db) as connection,
        ):
            roots = list(connection.execute("MATCH (n:Node) RETURN DISTINCT n.root"))
        assert sorted(row[0] for row in roots) == ["ceos-spine-1", "ceos-spine-2"]
