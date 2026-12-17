import asyncio
import threading
from pathlib import Path
from typing import Any, Iterator

import pytest

from norfab.clients.nfweb.topology.collector import TopologyCollector
from norfab.clients.nfweb.topology.config import TopologyConfig, TopologyLayersConfig
from norfab.clients.nfweb.topology.history import TopologyHistoryStore
from norfab.clients.nfweb.topology.layers import (
    CollectionContext,
    InterfacesLayer,
    InventoryLayer,
    LLDPLayer,
    _submit_job,
    discover_device_options,
)
from norfab.clients.nfweb.topology.models import LayerPatch, TopologyLogEntry


class CompletedFuture:
    def __init__(
        self,
        result: dict[str, Any],
        events: list[dict[str, Any]] | None = None,
    ) -> None:
        self._result = result
        self._events = events or []
        self.done_event = threading.Event()
        self.done_event.set()

    def result(self, timeout: int) -> dict[str, Any]:
        return self._result

    def events(self, timeout: int) -> Iterator[dict[str, Any]]:
        while self._events:
            yield self._events.pop(0)


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    def _job_result(self, service: str, task: str, **options: Any) -> dict[str, Any]:
        kwargs = options.get("kwargs", {})
        self.calls.append((service, task, kwargs))
        if (service, task) == ("nornir", "get_nornir_hosts"):
            return {
                "nornir-worker": {
                    "result": ["r1", "nornir-only"],
                    "errors": [],
                }
            }
        if (service, task) == ("nornir", "get_inventory"):
            hosts = {
                "r1": {
                    "hostname": "10.0.0.1",
                    "platform": "arista_eos",
                    "groups": ["eos"],
                    "username": "secret-user",
                    "password": "secret-password",
                    "data": {
                        "role": "spine",
                        "site": "dc1",
                        "status": "active",
                        "interfaces": [
                            {"name": "Loopback0", "ip_addresses": ["10.0.0.1/32"]}
                        ],
                        "connections": [
                            {
                                "source": "r1",
                                "target": "r2",
                                "source_interface": "Ethernet1",
                                "target_interface": "Ethernet1",
                                "status": "connected",
                            }
                        ],
                        "circuits": [
                            {
                                "cid": "INET-001",
                                "type": "internet-transit",
                                "status": "active",
                                "source": "r1",
                                "target": "provider-a",
                                "source_interface": "Ethernet2",
                                "target_interface": "NNI-1",
                                "provider": "provider-a",
                            }
                        ],
                        "bgp_peerings": [
                            {
                                "local_address": "10.0.0.1",
                                "remote_address": "10.0.0.2",
                                "peer_group": "FABRIC",
                                "state": "established",
                            }
                        ],
                    },
                },
                "r2": {
                    "hostname": "10.0.0.2",
                    "platform": "juniper_junos",
                    "groups": ["junos"],
                    "data": {
                        "role": "leaf",
                        "site": "dc1",
                        "status": "active",
                        "interfaces": {
                            "Loopback0": {"ip_addresses": [{"address": "10.0.0.2/32"}]}
                        },
                        "connections": {
                            "Ethernet1": {
                                "remote_device": "r1",
                                "remote_interface": "Ethernet1",
                                "cable": {"status": "connected"},
                            }
                        },
                        "circuits": {
                            "WAN-002": {
                                "interface": "Ethernet2",
                                "provider_network": "provider-b",
                                "remote_interface": "NNI-2",
                                "provider": "provider-b",
                                "status": "active",
                                "type": "cloud-connect",
                            }
                        },
                        "bgp_peerings": {
                            "r2-r1": {
                                "local_address": {"address": "10.0.0.2/32"},
                                "remote_address": {"address": "10.0.0.1/32"},
                                "peer_group": {"name": "FABRIC"},
                            }
                        },
                    },
                },
            }
            selected = kwargs.get("FL") or list(hosts)
            return {
                "nornir-worker": {
                    "result": {"hosts": {name: hosts[name] for name in selected}},
                    "errors": [],
                }
            }
        if (service, task) == ("netbox", "get_topology"):
            return {
                "netbox-worker": {
                    "errors": [],
                    "result": {
                        "nodes": [
                            {
                                "id": "r1",
                                "name": "r1",
                                "ip": "10.0.0.1/32",
                                "status": "active",
                                "site": "dc1",
                                "role": "netbox-spine",
                            },
                            {
                                "id": "r2",
                                "name": "r2",
                                "ip": "10.0.0.2/32",
                                "status": "active",
                                "site": "dc1",
                            },
                        ],
                        "links": [
                            {
                                "source": "r1",
                                "target": "r2",
                                "src_iface": "Ethernet1",
                                "dst_iface": "Ethernet1",
                                "cable_status": "connected",
                            }
                        ],
                    },
                }
            }
        if (service, task) == ("nornir", "parse_ttp"):
            if kwargs["get"] == "lldp_neighbors":
                result = {
                    "r1": [
                        {
                            "interface": "Ethernet1",
                            "remote_device": "r2",
                            "remote_interface": "Ethernet1",
                            "remote_chassi_id": "001c.7300.0001",
                            "remote_device_management_ip": "10.0.0.2",
                        }
                    ],
                    "r2": [
                        {
                            "interface": "Ethernet1",
                            "remote_device": "r1",
                            "remote_interface": "Ethernet1",
                        }
                    ],
                }
            elif kwargs["get"] == "bgp_neighbors":
                result = {
                    "r1": [{"remote_address": "10.0.0.2", "state": "established"}],
                    "r2": [{"remote_address": "10.0.0.1", "state": "idle"}],
                }
            elif kwargs["get"] == "interfaces_status":
                result = {
                    "r1": [
                        {
                            "name": "Ethernet1",
                            "status_admin": "up",
                            "status_oper": "up",
                            "speed_bps": 100_000_000_000,
                            "output_utilization": 42,
                        }
                    ],
                    "r2": [
                        {
                            "name": "Ethernet1",
                            "status_admin": "up",
                            "status_oper": "down",
                            "errors_in": 7,
                        }
                    ],
                }
            else:
                raise AssertionError(f"unexpected TTP getter: {kwargs['get']}")
            return {"nornir-worker": {"result": result, "errors": []}}
        raise AssertionError(f"unexpected job: {service}:{task}")

    def submit_job(self, service: str, task: str, **options: Any) -> CompletedFuture:
        return CompletedFuture(self._job_result(service, task, **options))


class TestTopologyCollector:
    def test_submit_job_captures_norfab_events(self) -> None:
        class EventClient:
            def submit_job(self, **kwargs: Any) -> CompletedFuture:
                return CompletedFuture(
                    {"worker": {"result": {}, "errors": []}},
                    [
                        {
                            "message": "fetched 2 devices",
                            "severity": "INFO",
                            "task": "get_topology",
                            "worker": "netbox-worker",
                            "status": "running",
                            "timestamp": "24-Aug-2026 10:00:00.000",
                        }
                    ],
                )

        context = CollectionContext(config=TopologyConfig())

        result = asyncio.run(
            _submit_job(
                EventClient(),
                context,
                "netbox",
                "get_topology",
                workers="any",
                kwargs={"device_regex": ".*"},
                timeout=60,
            )
        )

        assert result == {"worker": {"result": {}, "errors": []}}
        assert context.events[0].service == "netbox"
        assert context.events[0].worker == "netbox-worker"
        assert context.events[0].message == "fetched 2 devices"

    def test_submit_job_wait_does_not_block_event_loop(self) -> None:
        future = CompletedFuture({"worker": {"result": {}, "errors": []}})
        future.done_event.clear()

        class EventClient:
            def submit_job(self, **kwargs: Any) -> CompletedFuture:
                return future

        async def exercise() -> dict[str, Any]:
            context = CollectionContext(config=TopologyConfig())
            task = asyncio.create_task(
                _submit_job(
                    EventClient(),
                    context,
                    "netbox",
                    "get_topology",
                    workers="any",
                    kwargs={},
                    timeout=60,
                )
            )
            await asyncio.sleep(0)
            assert not task.done()
            future.done_event.set()
            return await task

        assert asyncio.run(exercise()) == {"worker": {"result": {}, "errors": []}}

    def test_submit_job_publishes_events_before_completion(self) -> None:
        future = CompletedFuture(
            {"worker": {"result": {}, "errors": []}},
            [{"message": "collecting device output"}],
        )
        future.done_event.clear()

        class EventClient:
            def submit_job(self, **kwargs: Any) -> CompletedFuture:
                return future

        async def exercise() -> None:
            received = asyncio.Event()

            async def on_event(event: Any) -> None:
                assert event.message == "collecting device output"
                assert not future.done_event.is_set()
                received.set()

            context = CollectionContext(config=TopologyConfig(), on_event=on_event)
            task = asyncio.create_task(
                _submit_job(
                    EventClient(),
                    context,
                    "nornir",
                    "parse_ttp",
                    workers="all",
                    kwargs={},
                    timeout=1,
                )
            )
            await asyncio.wait_for(received.wait(), timeout=1)
            assert not task.done()
            future.done_event.set()
            await task
            assert len(context.events) == 1

        asyncio.run(exercise())

    def test_progress_logs_match_persisted_snapshot(self, tmp_path: Path) -> None:
        async def exercise() -> None:
            entered = asyncio.Event()
            release = asyncio.Event()
            entries: list[TopologyLogEntry] = []

            class SlowLayer:
                name = "topology"
                refresh_interval = 30

                async def collect(
                    self, client: Any, context: CollectionContext
                ) -> LayerPatch:
                    entered.set()
                    await release.wait()
                    return LayerPatch(name=self.name)

            async def on_log(entry: TopologyLogEntry) -> None:
                entries.append(entry)

            history = TopologyHistoryStore(tmp_path / "progress.sqlite")
            collector = TopologyCollector(
                FakeClient(),
                TopologyConfig(devices=["r1"]),
                history,
                adapters=[SlowLayer()],
                on_log=on_log,
            )
            try:
                task = asyncio.create_task(collector.collect())
                await asyncio.wait_for(entered.wait(), timeout=1)
                assert not task.done()
                assert history.count() == 0
                assert entries[0].message == "collecting topology layer"
                release.set()
                snapshot = await task
                assert snapshot is not None
                persisted = history.logs(["r1"])
                assert [entry.id for entry in persisted] == [
                    f"{snapshot.snapshot_id}:event:0",
                    f"{snapshot.snapshot_id}:event:1",
                ]
                assert [
                    entry.model_dump(exclude={"collected_at"}) for entry in entries
                ] == [entry.model_dump(exclude={"collected_at"}) for entry in persisted]
                assert all(
                    entry.collected_at == snapshot.collected_at for entry in persisted
                )
            finally:
                history.close()

        asyncio.run(exercise())

    def test_device_discovery_uses_nornir_only(self) -> None:
        options, errors = asyncio.run(
            discover_device_options(FakeClient(), TopologyConfig())
        )

        assert errors == []
        assert [(option.name, option.sources) for option in options] == [
            ("nornir-only", ["nornir"]),
            ("r1", ["nornir"]),
        ]

    def test_lldp_normalizes_reverse_device_and_interface_names(self) -> None:
        class AliasClient(FakeClient):
            def _job_result(
                self, service: str, task: str, **options: Any
            ) -> dict[str, Any]:
                getter = options["kwargs"]["get"]
                if getter == "lldp_neighbors":
                    result = {
                        "R1": [
                            {
                                "interface": "Ethernet1",
                                "remote_device": "r2.example.com.",
                                "remote_interface": "Et1",
                            }
                        ],
                        "r2": [
                            {
                                "interface": "Et1",
                                "remote_device": "r1.example.com",
                                "remote_interface": "Eth1",
                            }
                        ],
                    }
                elif getter == "interfaces_status":
                    result = {
                        "r1": [
                            {
                                "name": "Et1",
                                "status_oper": "up",
                                "output_utilization": 27,
                            }
                        ],
                        "R2": [{"name": "Ethernet1", "status_oper": "down"}],
                    }
                else:
                    raise AssertionError(f"unexpected getter: {getter}")
                return {"nornir-worker": {"result": result, "errors": []}}

        context = CollectionContext(
            config=TopologyConfig(devices=["r1", "r2"]),
            devices=["r1", "r2"],
        )
        client = AliasClient()

        async def collect_layers() -> tuple[LayerPatch, LayerPatch]:
            lldp = await LLDPLayer().collect(client, context)
            interfaces = await InterfacesLayer().collect(client, context)
            return lldp, interfaces

        lldp, interfaces = asyncio.run(collect_layers())
        _, links = TopologyCollector._merge([lldp, interfaces])

        assert list(links) == ["topology:r1:ethernet1--r2:ethernet1"]
        link = next(iter(links.values()))
        assert {link.source, link.target} == {"r1", "r2"}
        assert link.metrics["source_output_utilization"] == 27
        assert link.health == "critical"

    @pytest.mark.parametrize("bgp_enabled", [True, False])
    def test_inventory_layer_preserves_list_and_mapping_records(
        self, bgp_enabled: bool
    ) -> None:
        client = FakeClient()
        config = TopologyConfig(layers=TopologyLayersConfig(bgp=bgp_enabled))
        context = CollectionContext(config=config, devices=["r1", "r2"])

        patch = asyncio.run(InventoryLayer().collect(client, context))

        assert patch.errors == []
        assert client.calls == [("nornir", "get_inventory", {"FL": ["r1", "r2"]})]
        assert context.ip_to_device == {"10.0.0.1": "r1", "10.0.0.2": "r2"}
        assert [
            (
                link.source,
                link.target,
                link.attributes["source_interface"],
                link.attributes["target_interface"],
            )
            for link in patch.links
            if link.layer == "topology" and "cid" not in link.attributes
        ] == [
            ("r1", "r2", "Ethernet1", "Ethernet1"),
            ("r2", "r1", "Ethernet1", "Ethernet1"),
        ]
        assert [
            (link.attributes["cid"], link.source, link.target)
            for link in patch.links
            if "cid" in link.attributes
        ] == [("INET-001", "r1", "provider-a"), ("WAN-002", "r2", "provider-b")]
        bgp_links = [link for link in patch.links if link.layer == "bgp"]
        if bgp_enabled:
            assert [(link.source, link.target) for link in bgp_links] == [
                ("r1", "r2"),
                ("r2", "r1"),
            ]
            assert [link.attributes["peer_group"] for link in bgp_links] == [
                "FABRIC",
                "FABRIC",
            ]
            assert {link.id for link in bgp_links} == {"bgp:10.0.0.1--10.0.0.2"}
        else:
            assert bgp_links == []

    def test_collector_merges_live_layers_and_interface_health(
        self, tmp_path: Path
    ) -> None:
        client = FakeClient()
        config = TopologyConfig(devices=["r1", "r2"])
        history = TopologyHistoryStore(tmp_path / "nfweb.sqlite")
        collector = TopologyCollector(client=client, config=config, history=history)

        snapshot = asyncio.run(collector.collect_once())

        assert snapshot.status == "complete"
        assert snapshot.layers == ["topology", "lldp", "bgp", "interfaces"]
        assert {node.id for node in snapshot.nodes} == {
            "provider-a",
            "provider-b",
            "r1",
            "r2",
        }
        assert (
            next(node for node in snapshot.nodes if node.id == "r2").health == "healthy"
        )
        topology_link = next(
            link
            for link in snapshot.links
            if link.layer == "topology" and {link.source, link.target} == {"r1", "r2"}
        )
        assert topology_link.health == "critical"
        assert topology_link.origin == ["live-lldp", "netbox", "nornir"]
        assert topology_link.metrics["source_output_utilization"] == 42
        assert topology_link.metrics["target_errors_in"] == 7
        assert topology_link.attributes["source_status_oper"] == "up"
        assert topology_link.attributes["remote_chassi_id"] == "001c.7300.0001"
        r1 = next(node for node in snapshot.nodes if node.id == "r1")
        assert r1.origin == ["live-lldp", "netbox", "nornir"]
        assert r1.attributes["role"] == "netbox-spine"
        assert "kind" not in r1.model_dump()
        assert "username" not in r1.attributes
        assert "password" not in r1.attributes
        bgp_links = [link for link in snapshot.links if link.layer == "bgp"]
        assert len(bgp_links) == 1
        assert bgp_links[0].id == "bgp:10.0.0.1--10.0.0.2"
        assert bgp_links[0].attributes["peer_group"] == "FABRIC"
        circuit = next(link for link in snapshot.links if link.attributes.get("cid"))
        assert circuit.attributes["type"] == "internet-transit"
        assert circuit.origin == ["nornir"]
        assert all(task != "crud_read" for _, task, _ in client.calls)
        assert all(task != "get_devices" for _, task, _ in client.calls)
        inventory_call = next(
            call for call in client.calls if call[:2] == ("nornir", "get_inventory")
        )
        assert inventory_call[2] == {"FL": ["r1", "r2"]}
        topology_call = next(
            call for call in client.calls if call[:2] == ("netbox", "get_topology")
        )
        assert topology_call[2] == {"devices": ["r1", "r2"]}
        first_collection_calls = len(client.calls)
        asyncio.run(collector.collect_once())
        assert len(client.calls) == first_collection_calls
        asyncio.run(collector.collect_once(force=True))
        assert len(client.calls) > first_collection_calls
        asyncio.run(collector.stop())
        history.close()

    def test_collector_reports_partial_worker_failure(self, tmp_path: Path) -> None:
        class PartialClient(FakeClient):
            def _job_result(
                self, service: str, task: str, **options: Any
            ) -> dict[str, Any]:
                if service == "nornir":
                    return {
                        "nornir-worker": {
                            "failed": True,
                            "errors": ["device connection failed"],
                            "result": None,
                        }
                    }
                return super()._job_result(service, task, **options)

        history = TopologyHistoryStore(tmp_path / "nfweb.sqlite")
        collector = TopologyCollector(
            PartialClient(), TopologyConfig(devices=["r1", "r2"]), history
        )

        snapshot = asyncio.run(collector.collect_once())

        assert snapshot.status == "partial"
        assert snapshot.nodes
        assert any(
            "device connection failed" in error.message for error in snapshot.errors
        )
        asyncio.run(collector.stop())
        history.close()

    def test_collector_keeps_partial_worker_payload(self, tmp_path: Path) -> None:
        class PartialPayloadClient(FakeClient):
            def _job_result(
                self, service: str, task: str, **options: Any
            ) -> dict[str, Any]:
                response = super()._job_result(service, task, **options)
                if service == "netbox" and task == "get_topology":
                    response["netbox-worker"]["errors"] = [
                        "one cable could not be read"
                    ]
                return response

        history = TopologyHistoryStore(tmp_path / "nfweb.sqlite")
        collector = TopologyCollector(
            PartialPayloadClient(), TopologyConfig(devices=["r1", "r2"]), history
        )

        snapshot = asyncio.run(collector.collect_once())

        assert snapshot.status == "partial"
        assert {node.id for node in snapshot.nodes} == {
            "provider-a",
            "provider-b",
            "r1",
            "r2",
        }
        assert any(
            "one cable could not be read" in error.message for error in snapshot.errors
        )
        asyncio.run(collector.stop())
        history.close()

    def test_empty_selection_does_not_collect(self, tmp_path: Path) -> None:
        client = FakeClient()
        history = TopologyHistoryStore(tmp_path / "nfweb.sqlite")
        collector = TopologyCollector(client, TopologyConfig(), history)

        assert asyncio.run(collector.collect()) is None
        assert client.calls == []
        assert history.count() == 0

        asyncio.run(collector.stop())
        history.close()

    def test_device_selection_collects_selected_scope(self, tmp_path: Path) -> None:
        client = FakeClient()
        history = TopologyHistoryStore(tmp_path / "nfweb.sqlite")
        collector = TopologyCollector(client, TopologyConfig(), history)

        snapshot = asyncio.run(collector.select_devices(["r1"]))

        assert snapshot is not None
        assert snapshot.devices == ["r1"]
        assert history.count() == 1
        topology_call = next(
            call for call in client.calls if call[:2] == ("netbox", "get_topology")
        )
        assert topology_call[2] == {"devices": ["r1"]}

        asyncio.run(collector.stop())
        history.close()

    def test_scale_profiles_cover_current_ttp_getter_commands(self) -> None:
        yaml = pytest.importorskip("yaml")
        ttp = pytest.importorskip("ttp").ttp
        get_template = pytest.importorskip("ttp_templates").get_template
        scale = Path(__file__).parents[2] / "nf_inventory_scale"
        hosts = yaml.safe_load(
            (scale / "fakenos/network.yaml").read_text(encoding="utf-8")
        )["hosts"]
        inputs = [
            parameters
            for getter in ("lldp_neighbors", "bgp_neighbors", "interfaces_status")
            for template_inputs in ttp(
                template=get_template(get=getter), log_level="ERROR"
            )
            .get_input_load()
            .values()
            for parameters in template_inputs.values()
        ]
        for name, host in hosts.items():
            profile = scale / "fakenos/nos" / f"{name}.yaml"
            commands = yaml.safe_load(profile.read_text(encoding="utf-8"))["commands"]
            for parameters in inputs:
                if host["platform"] in parameters.get("platform", []):
                    missing = set(parameters["commands"]) - set(commands)
                    assert (
                        not missing
                    ), f"{name} lacks getter commands: {sorted(missing)}"
