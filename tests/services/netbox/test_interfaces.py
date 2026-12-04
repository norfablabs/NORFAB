import pprint
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from norfab.models import Result
from norfab.workers.netbox_worker.interfaces_tasks import NetboxInterfacesTasks
from norfab.workers.netbox_worker.netbox_models import (
    GetInterfacesInput,
    SyncAllInput,
    SyncDeviceInterfacesInput,
)
from norfab.workers.netbox_worker.netbox_worker import NetboxWorker

try:
    from tests.services.netbox.common import (
        cache_options,
        clear_nb_cache,
        delete_branch,
        delete_interfaces,
        delete_interfaces_with_description,
        get_nb_version,
        get_pynetbox,
    )
except ModuleNotFoundError as exc:
    if exc.name not in {
        "tests",
        "tests.services",
        "tests.services.netbox",
        "tests.services.netbox.common",
    }:
        raise
    from services.netbox.common import (
        cache_options,
        clear_nb_cache,
        delete_branch,
        delete_interfaces,
        delete_interfaces_with_description,
        get_nb_version,
        get_pynetbox,
    )

pytestmark = pytest.mark.netbox


@pytest.mark.netbox_get_interfaces
class TestGetInterfaces:
    nb_version = None

    def test_get_interfaces_raise_on_empty_model(self) -> None:
        """Validate the default and NFCLI alias for empty-result handling."""
        assert GetInterfacesInput().raise_on_empty is True
        assert (
            GetInterfacesInput.model_validate({"raise-on-empty": False}).raise_on_empty
            is False
        )

    def test_get_interfaces_allow_empty_result(self, nfclient: Any) -> None:
        """Return an empty device mapping when raise_on_empty is disabled."""
        device = "fn-junos-1"
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={
                "devices": [device],
                "interface_list": ["__norfab_test_nonexistent_interface__"],
                "raise_on_empty": False,
                "cache": False,
            },
        )

        for worker, res in ret.items():
            assert res["failed"] is False, f"{worker} failed - {res}"
            assert res["result"] == {device: {}}

    def test_get_interfaces(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)
        clear_nb_cache("get_interfaces*", nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={"devices": ["ceos1", "fceos4"]},
        )
        pprint.pprint(ret)

        for worker, res in ret.items():
            assert "ceos1" in res["result"], f"{worker} returned no results for ceos1"
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                for intf_name, intf_data in interfaces.items():
                    assert all(
                        k in intf_data
                        for k in [
                            "enabled",
                            "description",
                            "mtu",
                            "parent",
                            "mode",
                            "untagged_vlan",
                            "vrf",
                            "tagged_vlans",
                            "tags",
                            "custom_fields",
                            "last_updated",
                            "bridge",
                            "child_interfaces",
                            "bridge_interfaces",
                            "member_interfaces",
                            "wwn",
                            "duplex",
                            "speed",
                        ]
                    ), f"{worker}:{device}:{intf_name} not all data returned"
                    if self.nb_version >= (4, 2, 0):
                        assert "mac_addresses" in intf_data
                    else:
                        assert "mac_address" in intf_data

    def test_get_interfaces_with_instance(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)
        clear_nb_cache("get_interfaces*", nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={"devices": ["ceos1", "fceos4"], "instance": "prod"},
        )
        pprint.pprint(ret)

        for worker, res in ret.items():
            assert "ceos1" in res["result"], f"{worker} returned no results for ceos1"
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                for intf_name, intf_data in interfaces.items():
                    assert all(
                        k in intf_data
                        for k in [
                            "enabled",
                            "description",
                            "mtu",
                            "parent",
                            "mode",
                            "untagged_vlan",
                            "vrf",
                            "tagged_vlans",
                            "tags",
                            "custom_fields",
                            "last_updated",
                            "bridge",
                            "child_interfaces",
                            "bridge_interfaces",
                            "member_interfaces",
                            "wwn",
                            "duplex",
                            "speed",
                        ]
                    ), f"{worker}:{device}:{intf_name} not all data returned"
                    if self.nb_version >= (4, 2, 0):
                        assert "mac_addresses" in intf_data
                    else:
                        assert "mac_address" in intf_data

    def test_get_interfaces_dry_run(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={"devices": ["ceos1", "fceos4"], "dry_run": True},
        )
        pprint.pprint(ret)

        for worker, res in ret.items():
            assert res["result"] == {
                "filter_params": {"device": ["ceos1", "fceos4"]}
            }, f"{worker} did not return correct query string"

    def test_get_interfaces_add_ip(self, nfclient):
        clear_nb_cache("get_interfaces*", nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={"devices": ["ceos1", "fceos4"], "ip_addresses": True},
        )
        pprint.pprint(ret)

        for worker, res in ret.items():
            assert "ceos1" in res["result"], f"{worker} returned no results for ceos1"
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                for intf_name, intf_data in interfaces.items():
                    assert (
                        "ip_addresses" in intf_data
                    ), f"{worker}:{device}:{intf_name} no IP addresses data returned"
                    for ip in intf_data["ip_addresses"]:
                        assert all(
                            k in ip
                            for k in [
                                "address",
                                "family",
                            ]
                        ), f"{worker}:{device}:{intf_name} not all IP data returned"

    def test_get_interfaces_add_inventory_items(self, nfclient):
        clear_nb_cache("get_interfaces*", nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={
                "devices": ["ceos1", "fceos4"],
                "inventory_items": True,
            },
        )
        pprint.pprint(ret, width=200)

        for worker, res in ret.items():
            assert "ceos1" in res["result"], f"{worker} returned no results for ceos1"
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                for intf_name, intf_data in interfaces.items():
                    assert (
                        "inventory_items" in intf_data
                    ), f"{worker}:{device}:{intf_name} no inventory items data returned"
                    for item in intf_data["inventory_items"]:
                        assert all(
                            k in item
                            for k in [
                                "name",
                                "role",
                                "manufacturer",
                                "custom_fields",
                                "serial",
                            ]
                        ), f"{worker}:{device}:{intf_name} not all inventory item data returned"

    def test_get_interfaces_with_interface_regex(self, nfclient):
        clear_nb_cache("get_interfaces*", nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={
                "devices": ["ceos1", "fceos4"],
                "interface_regex": "loop.+",
            },
        )
        pprint.pprint(ret, width=200)

        for worker, res in ret.items():
            assert "ceos1" in res["result"], f"{worker} returned no results for ceos1"
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                for intf_name, intf_data in interfaces.items():
                    assert (
                        "loopback" in intf_name.lower()
                    ), f"{worker}:{device}:{intf_name} interface name does not match regex pattern"

    def test_get_interfaces_with_interface_list(self, nfclient):
        clear_nb_cache("get_interfaces*", nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={
                "devices": ["fceos4"],
                "interface_list": ["eth9", "eth8"],
            },
        )
        pprint.pprint(ret, width=200)

        for worker, res in ret.items():
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                assert "eth8" in interfaces, f"{worker}:{device}:eth8 no interface data"
                assert "eth9" in interfaces, f"{worker}:{device}:eth9 no interface data"
                assert (
                    len(interfaces) == 2
                ), f"{worker}:{device} was expecting only 2 interfaces"

    def test_get_interfaces_force_cache_missing_interface(self, nfclient: Any) -> None:
        """Fetch missing interfaces when a forced cache read follows a subset read."""
        worker = "netbox-worker-1.1"
        for cache, names in [
            ("refresh", ["eth8"]),
            ("force", ["eth8", "eth9"]),
        ]:
            result = nfclient.run_job(
                "netbox",
                "get_interfaces",
                workers=[worker],
                kwargs={
                    "devices": ["fceos4"],
                    "interface_list": names,
                    "cache": cache,
                },
            )[worker]
            assert result["failed"] is False, result["errors"]
            assert set(result["result"]["fceos4"]) == set(names)

    @pytest.mark.parametrize("cache", cache_options)
    def test_get_interfaces_cache(self, nfclient, cache):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)
        ret = nfclient.run_job(
            "netbox",
            "get_interfaces",
            workers="any",
            kwargs={"devices": ["ceos1", "fceos4"], "cache": cache},
        )
        pprint.pprint(ret)

        for worker, res in ret.items():
            assert res["failed"] is False, f"{worker}: {res['errors']}"
            assert "ceos1" in res["result"], f"{worker} returned no results for ceos1"
            assert "fceos4" in res["result"], f"{worker} returned no results for fceos4"
            for device, interfaces in res["result"].items():
                assert isinstance(
                    interfaces, dict
                ), f"{worker}:{device} did not return interfaces dictionary"
                for intf_name, intf_data in interfaces.items():
                    assert all(
                        k in intf_data
                        for k in [
                            "enabled",
                            "description",
                            "mtu",
                            "parent",
                            "mode",
                            "untagged_vlan",
                            "vrf",
                            "tagged_vlans",
                            "tags",
                            "custom_fields",
                            "last_updated",
                            "bridge",
                            "child_interfaces",
                            "bridge_interfaces",
                            "member_interfaces",
                            "wwn",
                            "duplex",
                            "speed",
                        ]
                    ), f"{worker}:{device}:{intf_name} not all data returned"
                    if self.nb_version >= (4, 2, 0):
                        assert "mac_addresses" in intf_data
                    else:
                        assert "mac_address" in intf_data

    def test_get_interfaces_cache_isolates_enrichment(self, nfclient: Any) -> None:
        for cache, enrich in [("refresh", False), ("force", True), ("force", False)]:
            result = nfclient.run_job(
                "netbox",
                "get_interfaces",
                workers=["netbox-worker-1.1"],
                kwargs={
                    "devices": ["fceos4"],
                    "interface_list": ["eth1", "loopback0"],
                    "cache": cache,
                    "ip_addresses": enrich,
                    "inventory_items": enrich,
                },
            )["netbox-worker-1.1"]
            assert not result["failed"], result["errors"]
            interfaces = result["result"]["fceos4"]
            ips = interfaces["loopback0"]["ip_addresses"]
            items = interfaces["eth1"]["inventory_items"]
            if enrich:
                assert "1.0.1.4/32" in {ip["address"] for ip in ips}
                assert "SFP-1G-T" in {item["name"] for item in items}
            else:
                assert ips == items == []

    def test_get_interfaces_with_branch_bypasses_cache(
        self, nfclient: Any, netbox: Any
    ) -> None:
        worker = "netbox-worker-1.1"
        branch = "norfab-get-interfaces-cache"
        device = "fceos4"
        name = "NORFAB-GET-INTERFACES-CACHE"
        delete_branch(branch, nfclient)
        interface = netbox.dcim.interfaces.create(
            device=netbox.dcim.devices.get(name=device).id,
            name=name,
            type="virtual",
            description="main",
        )
        kwargs = {"devices": [device], "interface_list": [name], "cache": "refresh"}
        try:
            for target, expected in [
                (None, "main"),
                (branch, "branch"),
                (None, "main"),
            ]:
                if target:
                    update = nfclient.run_job(
                        "netbox",
                        "crud_update",
                        workers=[worker],
                        kwargs={
                            "object_type": "dcim.interfaces",
                            "data": {"id": interface.id, "description": expected},
                            "branch": target,
                        },
                    )[worker]
                    assert not update["failed"], update["errors"]
                result = nfclient.run_job(
                    "netbox",
                    "get_interfaces",
                    workers=[worker],
                    kwargs={**kwargs, "branch": target},
                )[worker]
                assert not result["failed"], result["errors"]
                assert result["result"][device][name]["description"] == expected
                kwargs["cache"] = "force"
        finally:
            delete_branch(branch, nfclient)
            interface.delete()

    def test_get_interfaces_brief_preserves_full_cache(self, nfclient: Any) -> None:
        worker = "netbox-worker-1.1"
        kwargs = {
            "devices": ["fceos4"],
            "interface_list": ["eth11"],
            "ip_addresses": True,
        }
        for brief, cache in [(True, "refresh"), (False, "force")]:
            result = nfclient.run_job(
                "netbox",
                "get_interfaces",
                workers=[worker],
                kwargs={**kwargs, "brief": brief, "cache": cache},
            )[worker]
            assert not result["failed"], result["errors"]
            if brief:
                projected = result["result"]["fceos4"]["eth11"]
            else:
                full = result["result"]["fceos4"]["eth11"]

        endpoint = full["connected_endpoints"][0]
        peer = projected["connected_endpoints"][0]
        assert "last_updated" in full
        assert projected.keys() == {
            "id",
            "name",
            "description",
            "enabled",
            "custom_fields",
            "vrf",
            "type",
            "ip_addresses",
            "connected_endpoints",
        }
        assert projected["type"] == full["type"]["value"]
        assert projected["vrf"] == full["vrf"]
        ip = next(ip for ip in full["ip_addresses"] if ip["address"] == "10.0.1.1/30")
        assert {
            "id": ip["id"],
            "address": "10.0.1.1/30",
            "family": "IPv4",
        } in projected["ip_addresses"]
        assert peer == {
            "id": endpoint["id"],
            "name": endpoint["name"],
            "device_name": endpoint["device"]["name"],
            "device_id": endpoint["device"]["id"],
        }


@pytest.mark.netbox_update_interfaces_description
class TestUpdateInterfacesDescription:
    DEVICE = "fceos4"
    INTERFACE = "loopback0"
    DESCRIPTION = "TEST_UPDATE_DESCRIPTION loopback0 none virtual"
    CONNECTED_VIRTUAL_INTERFACE = "Port-Channel1.101"
    CONNECTED_VIRTUAL_DESCRIPTION = "TEST_UPDATE_DESCRIPTION fceos5 ae5.101 virtual"
    CONNECTED_INTERFACE = "eth11"
    CONNECTED_INTERFACE_DESCRIPTION = "TEST_UPDATE_DESCRIPTION fceos5 eth11 interface"
    STATIC_DESCRIPTION = "TEST_UPDATE_DESCRIPTION static loopback0"

    @staticmethod
    def _set_interface_description(nfclient, device, interface, description):
        pynb = get_pynetbox(nfclient)
        nb_interface = pynb.dcim.interfaces.get(device=device, name=interface)
        assert nb_interface is not None, f"{device}:{interface} not found in NetBox"
        nb_interface.description = description
        nb_interface.save()

    @staticmethod
    def _get_interface(nfclient, device, interface):
        pynb = get_pynetbox(nfclient)
        return pynb.dcim.interfaces.get(device=device, name=interface)

    @staticmethod
    def _assert_description_result(ret, device, interface, before, after):
        for worker, res in ret.items():
            assert not res["errors"], f"{worker} - received error"
            assert device in res["result"], f"{worker} missing {device}"
            assert (
                interface in res["result"][device]
            ), f"{worker} missing {device}:{interface}"
            assert res["result"][device][interface] == {
                "-": before,
                "+": after,
            }

    def test_update_virtual_interface_description_without_connection_data(
        self, nfclient
    ):
        self._set_interface_description(nfclient, self.DEVICE, self.INTERFACE, "")

        try:
            ret = nfclient.run_job(
                "netbox",
                "update_interfaces_description",
                workers="any",
                kwargs={
                    "devices": [self.DEVICE],
                    "interfaces": [self.INTERFACE],
                    "description_template": (
                        "TEST_UPDATE_DESCRIPTION {{ interface.name }} "
                        "{{ remote_device or 'none' }} {{ termination_type }}"
                    ),
                },
            )
            pprint.pprint(ret)

            self._assert_description_result(
                ret, self.DEVICE, self.INTERFACE, "", self.DESCRIPTION
            )

            nb_interface = self._get_interface(nfclient, self.DEVICE, self.INTERFACE)
            assert (
                nb_interface.description == self.DESCRIPTION
            ), f"{self.DEVICE}:{self.INTERFACE} description was not updated"
        finally:
            self._set_interface_description(nfclient, self.DEVICE, self.INTERFACE, "")

    def test_update_virtual_interface_description_dry_run(self, nfclient):
        self._set_interface_description(nfclient, self.DEVICE, self.INTERFACE, "")

        ret = nfclient.run_job(
            "netbox",
            "update_interfaces_description",
            workers="any",
            kwargs={
                "devices": [self.DEVICE],
                "interfaces": [self.INTERFACE],
                "description_template": (
                    "TEST_UPDATE_DESCRIPTION {{ interface.name }} "
                    "{{ remote_device or 'none' }} {{ termination_type }}"
                ),
                "dry_run": True,
            },
        )
        pprint.pprint(ret)

        self._assert_description_result(
            ret, self.DEVICE, self.INTERFACE, "", self.DESCRIPTION
        )
        nb_interface = self._get_interface(nfclient, self.DEVICE, self.INTERFACE)
        assert (
            nb_interface.description == ""
        ), f"{self.DEVICE}:{self.INTERFACE} description changed during dry run"

    def test_update_virtual_interface_description_static_mapping(self, nfclient):
        self._set_interface_description(nfclient, self.DEVICE, self.INTERFACE, "")

        try:
            ret = nfclient.run_job(
                "netbox",
                "update_interfaces_description",
                workers="any",
                kwargs={
                    "devices": [self.DEVICE],
                    "descriptions": {self.INTERFACE: self.STATIC_DESCRIPTION},
                },
            )
            pprint.pprint(ret)

            self._assert_description_result(
                ret, self.DEVICE, self.INTERFACE, "", self.STATIC_DESCRIPTION
            )
            nb_interface = self._get_interface(nfclient, self.DEVICE, self.INTERFACE)
            assert (
                nb_interface.description == self.STATIC_DESCRIPTION
            ), f"{self.DEVICE}:{self.INTERFACE} static description was not updated"
        finally:
            self._set_interface_description(nfclient, self.DEVICE, self.INTERFACE, "")

    def test_update_connected_virtual_interface_description_from_connection_data(
        self, nfclient
    ):
        self._set_interface_description(
            nfclient, self.DEVICE, self.CONNECTED_VIRTUAL_INTERFACE, ""
        )

        try:
            ret = nfclient.run_job(
                "netbox",
                "update_interfaces_description",
                workers="any",
                kwargs={
                    "devices": [self.DEVICE],
                    "interfaces": [self.CONNECTED_VIRTUAL_INTERFACE],
                    "description_template": (
                        "TEST_UPDATE_DESCRIPTION {{ remote_device }} "
                        "{{ remote_interface }} {{ termination_type }}"
                    ),
                },
            )
            pprint.pprint(ret)

            self._assert_description_result(
                ret,
                self.DEVICE,
                self.CONNECTED_VIRTUAL_INTERFACE,
                "",
                self.CONNECTED_VIRTUAL_DESCRIPTION,
            )
            nb_interface = self._get_interface(
                nfclient, self.DEVICE, self.CONNECTED_VIRTUAL_INTERFACE
            )
            assert (
                nb_interface.description == self.CONNECTED_VIRTUAL_DESCRIPTION
            ), f"{self.DEVICE}:{self.CONNECTED_VIRTUAL_INTERFACE} was not updated"
        finally:
            self._set_interface_description(
                nfclient, self.DEVICE, self.CONNECTED_VIRTUAL_INTERFACE, ""
            )

    def test_update_connected_interface_description_from_connection_data(
        self, nfclient
    ):
        self._set_interface_description(
            nfclient, self.DEVICE, self.CONNECTED_INTERFACE, ""
        )

        try:
            ret = nfclient.run_job(
                "netbox",
                "update_interfaces_description",
                workers="any",
                kwargs={
                    "devices": [self.DEVICE],
                    "interfaces": [self.CONNECTED_INTERFACE],
                    "description_template": (
                        "TEST_UPDATE_DESCRIPTION {{ remote_device }} "
                        "{{ remote_interface }} {{ termination_type }}"
                    ),
                },
            )
            pprint.pprint(ret)

            self._assert_description_result(
                ret,
                self.DEVICE,
                self.CONNECTED_INTERFACE,
                "",
                self.CONNECTED_INTERFACE_DESCRIPTION,
            )
            nb_interface = self._get_interface(
                nfclient, self.DEVICE, self.CONNECTED_INTERFACE
            )
            assert (
                nb_interface.description == self.CONNECTED_INTERFACE_DESCRIPTION
            ), f"{self.DEVICE}:{self.CONNECTED_INTERFACE} was not updated"
        finally:
            self._set_interface_description(
                nfclient, self.DEVICE, self.CONNECTED_INTERFACE, ""
            )


@pytest.mark.netbox_sync_device_interfaces
class TestSyncDeviceInterfaces:
    # Parse data provides these TEST_SYNC_ interfaces on all ceos devices.
    # Live state comes from FakeNOS cEOS command output parsed by Nornir parse_ttp.
    ALL_DEVICES = [
        "fn-if-sp-1",
        "fn-if-sp-2",
        "fn-if-lf-1",
        "fn-if-lf-2",
        "fn-if-lf-3",
    ]
    SPINE_DEVICES = ["fn-if-sp-1", "fn-if-sp-2"]
    # Keys present in a live-run per-device result dict
    LIVE_RUN_KEYS = {"created", "updated", "deleted", "in_sync"}
    # Keys present in a dry-run per-device result dict
    DRY_RUN_KEYS = {"create", "delete", "update", "in_sync"}
    # TEST_SYNC interfaces expected in live data for spine-1 / spine-2
    TEST_SYNC_INTERFACES = {
        "Port-Channel41",
        "Ethernet6",
        "Ethernet7",
        "Ethernet8",
        "Ethernet9",
        "Ethernet9.610",
        "Loopback10",
        "Loopback11",
    }

    @pytest.fixture(scope="class", name="nfclient")
    def interface_sync_client(self, nfclient, netbox):
        self._ensure_netbox_devices(netbox)
        return nfclient

    def test_sync_interfaces_classifies_support_from_configuration(self) -> None:
        def parse_ttp(
            _service: str, _task: str, *, kwargs: dict, **_options: object
        ) -> dict:
            if kwargs["get"] == "interfaces":
                return {
                    "worker-one": Result(
                        result={}, resources_unsupported=["console"]
                    ).model_dump(),
                    "worker-two": Result(result={"router": []}).model_dump(),
                }
            return {
                "worker-one": Result(
                    result={}, resources_unsupported=kwargs["FL"]
                ).model_dump()
            }

        worker = SimpleNamespace(
            name="netbox-test",
            default_instance="test",
            is_url=lambda value: False,
            _get_pynetbox=lambda *args, **kwargs: SimpleNamespace(
                dcim=SimpleNamespace(devices=object())
            ),
            bulk_filter=lambda endpoint, **kwargs: [
                SimpleNamespace(
                    id=index, name=name, device_type=SimpleNamespace(model="test")
                )
                for index, name in enumerate(kwargs["name"], start=1)
            ],
            get_interfaces=lambda **kwargs: Result(
                result={
                    "console": {"eth0": {"id": 101, "type": {"value": "other"}}},
                    "router": {},
                }
            ),
            client=SimpleNamespace(run_job=parse_ttp),
            make_diff=lambda source, target: NetboxWorker.make_diff(
                None, source, target
            ),
        )

        result = NetboxInterfacesTasks.sync_device_interfaces(
            worker,
            job=SimpleNamespace(event=lambda *args, **kwargs: None),
            devices=["console", "router"],
            dry_run=True,
            process_deletions=True,
        )

        assert not result.failed
        assert result.errors == result.resources_failed == []
        assert result.resources_unsupported == ["console"]
        assert set(result.result) == set(result.diff) == {"router"}
        assert result.diff["router"]["delete"] == []

    @pytest.mark.parametrize("dry_run", [True, False])
    def test_sync_interfaces_clears_manual_mark_only_on_cabled_updates(
        self,
        dry_run: bool,
    ) -> None:
        worker = Mock(default_instance="test")
        worker.name = "netbox-test"
        worker.is_url.return_value = False
        worker.make_diff.side_effect = lambda source, target: NetboxWorker.make_diff(
            None, source, target
        )
        worker.bulk_filter.return_value = [
            SimpleNamespace(
                id=1, name="router", device_type=SimpleNamespace(model="test")
            )
        ]
        cabled = {"id": 10, "type": {"value": "other"}, "cable": {"id": 2}}
        worker.get_interfaces.return_value = Result(
            result={
                "router": {
                    "eth0": {**cabled, "mark_connected": True},
                    "eth1": {**cabled, "id": 11, "cable": None, "mark_connected": True},
                    "eth2": {**cabled, "id": 12, "mark_connected": False},
                    "eth3": {**cabled, "id": 13, "mark_connected": True},
                }
            }
        )
        live = [
            {"name": name, "type": "other", "description": description}
            for name, description in (
                ("eth0", "up"),
                ("eth1", "up"),
                ("eth2", "up"),
                ("eth3", ""),
            )
        ]
        worker.client.run_job.side_effect = [
            {"nornir": Result(result={"router": records}).model_dump()}
            for records in (live, [])
        ]

        result = NetboxInterfacesTasks.sync_device_interfaces(
            worker, job=Mock(), devices=["router"], dry_run=dry_run
        )

        assert not result.failed, result.errors
        updates = result.diff["router"]["update"]
        assert updates["eth0"]["mark_connected"] == {
            "old_value": True,
            "new_value": False,
        }
        assert set(updates["eth1"]) == set(updates["eth2"]) == {"description"}
        assert result.diff["router"]["in_sync"] == ["eth3"]
        update = worker._get_pynetbox.return_value.dcim.interfaces.update
        if dry_run:
            assert result.result == result.diff
            update.assert_not_called()
        else:
            update.assert_called_once()
            payloads = {item["name"]: item for item in update.call_args.args[0]}
            assert set(payloads) == {"eth0", "eth1", "eth2"}
            assert payloads["eth0"]["mark_connected"] is False
            assert payloads["eth0"]["description"] == "up"
            assert "mark_connected" not in payloads["eth1"]
            assert "mark_connected" not in payloads["eth2"]

    def test_sync_device_interfaces_flags_defaults_and_aliases(self):
        defaults = SyncDeviceInterfacesInput()
        assert defaults.update_type is True
        assert defaults.batch_size == 1000
        assert (
            SyncDeviceInterfacesInput.model_validate({"batch-size": 1}).batch_size == 1
        )
        assert (
            SyncDeviceInterfacesInput.model_validate({"batch-size": 10_000}).batch_size
            == 10_000
        )
        for value in (0, -1, True, 1.5, "2"):
            with pytest.raises(ValidationError):
                SyncDeviceInterfacesInput.model_validate({"batch-size": value})

    def test_sync_device_interfaces_model_accepts_interface_mapping_url(self) -> None:
        model = SyncDeviceInterfacesInput.model_validate(
            {"interface-map": "nf://netbox/interface_map.yaml"}
        )
        assert model.interface_map == "nf://netbox/interface_map.yaml"

        sync_kwargs = {
            "sync_device_interfaces": {
                "interface_map": "nf://netbox/interface_map.yaml"
            }
        }
        sync_all = SyncAllInput.model_validate({"sync-kwargs": sync_kwargs})
        assert sync_all.sync_kwargs == sync_kwargs

    # ------------------------------------------------------------------ #
    # Class-level helpers                                                  #
    # ------------------------------------------------------------------ #

    @classmethod
    def _ensure_netbox_devices(cls, nb):
        """Create NetBox device records for FakeNOS-backed cEOS devices."""
        device_type = nb.dcim.device_types.get(slug="arista-ceos")
        role = nb.dcim.device_roles.get(name="VirtualRouter")
        tenant = nb.tenancy.tenants.get(name="NORFAB")
        site = nb.dcim.sites.get(name="NORFAB-LAB")
        platform = nb.dcim.platforms.get(name="arista_eos")

        for device_name in cls.ALL_DEVICES:
            device = nb.dcim.devices.get(name=device_name)
            if not device:
                device = nb.dcim.devices.create(
                    name=device_name,
                    device_type=device_type.id,
                    role=role.id,
                    tenant=tenant.id,
                    site=site.id,
                    platform=platform.id,
                )

            if not nb.dcim.interfaces.get(device=device_name, name="Loopback0"):
                nb.dcim.interfaces.create(
                    device=device.id,
                    name="Loopback0",
                    type="virtual",
                )
            if device_name == "fn-if-sp-1" and not nb.dcim.interfaces.get(
                device=device_name, name="Ethernet2"
            ):
                nb.dcim.interfaces.create(
                    device=device.id,
                    name="Ethernet2",
                    type="1000base-t",
                )

    @staticmethod
    def _cleanup(nfclient, devices):
        """Delete TEST_SYNC interfaces from NetBox."""
        delete_interfaces_with_description(nfclient, devices, "TEST_SYNC")

    @staticmethod
    def _sync(nfclient, devices, **extra_kwargs):
        """Run sync_device_interfaces and return the result dict."""
        return nfclient.run_job(
            "netbox",
            "sync_device_interfaces",
            workers="any",
            kwargs={"devices": devices, **extra_kwargs},
        )

    @staticmethod
    def _get_intf_id(nfclient, device, name):
        interface = get_pynetbox(nfclient).dcim.interfaces.get(device=device, name=name)
        assert interface is not None, f"Missing interface '{device}:{name}'"
        return interface.id

    @staticmethod
    def _patch_intf(nfclient, intf_id, patch):
        interface = get_pynetbox(nfclient).dcim.interfaces.get(intf_id)
        assert interface is not None, f"Missing interface ID {intf_id}"
        interface.update(patch)

    @staticmethod
    def _get_nb_intf(nfclient, device, name):
        """Fetch a single interface record from NetBox via pynetbox. Returns None if not found."""
        pynb = get_pynetbox(nfclient)
        return pynb.dcim.interfaces.get(device=device, name=name)

    # ------------------------------------------------------------------ #
    # Basic smoke tests                                                    #
    # ------------------------------------------------------------------ #

    def test_sync_device_interfaces(self, nfclient):
        """Clean TEST_SYNC interfaces from spines then sync. All TEST_SYNC interfaces
        must be created from live data with their parsed types; result must carry
        live-run keys."""
        self._cleanup(nfclient, self.SPINE_DEVICES)

        ret = self._sync(nfclient, self.SPINE_DEVICES)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.SPINE_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no results for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.LIVE_RUN_KEYS <= device_data.keys()
                ), f"{worker}:{device} missing keys in result, got: {set(device_data)}"
                assert device_data[
                    "created"
                ], f"{worker}:{device} no interfaces created after cleanup"

        assert (
            self._get_nb_intf(nfclient, "fn-if-sp-1", "Loopback10").type.value
            == "virtual"
        )
        assert (
            self._get_nb_intf(nfclient, "fn-if-sp-1", "Port-Channel41").type.value
            == "lag"
        )
        assert (
            self._get_nb_intf(nfclient, "fn-if-sp-1", "Ethernet8").type.value == "other"
        )

    def test_sync_device_interfaces_preserve_description_modes(
        self, nfclient: Any
    ) -> None:
        device = "fn-if-sp-1"
        self._sync(nfclient, [device])

        management = self._get_nb_intf(nfclient, device, "Management0")
        self._patch_intf(nfclient, management.id, {"description": "NetBox empty-live"})
        self._sync(nfclient, [device], filter_by_name="Management0")
        assert self._get_nb_intf(nfclient, device, "Management0").description == (
            "NetBox empty-live"
        )

        self._sync(
            nfclient,
            [device],
            filter_by_name="Management0",
            preserve_description=False,
        )
        assert self._get_nb_intf(nfclient, device, "Management0").description == ""

        loopback = self._get_nb_intf(nfclient, device, "Loopback10")
        self._patch_intf(nfclient, loopback.id, {"description": "NetBox curated"})
        self._sync(
            nfclient,
            [device],
            filter_by_name="Loopback10",
            preserve_description=True,
        )
        assert self._get_nb_intf(nfclient, device, "Loopback10").description == (
            "NetBox curated"
        )

        self._sync(
            nfclient,
            [device],
            filter_by_name="Loopback10",
            preserve_description=False,
        )
        assert self._get_nb_intf(nfclient, device, "Loopback10").description == (
            "TEST_SYNC_LOOPBACK_IPV4"
        )

    def test_sync_device_interfaces_all_devices(self, nfclient):
        """Clean TEST_SYNC from all 5 devices then sync. Each device must have
        at least one interface created."""
        self._cleanup(nfclient, self.ALL_DEVICES)

        ret = self._sync(nfclient, self.ALL_DEVICES)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.ALL_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no results for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.LIVE_RUN_KEYS <= device_data.keys()
                ), f"{worker}:{device} missing keys in result"
                assert device_data[
                    "created"
                ], f"{worker}:{device} no interfaces created after cleanup"

    def test_sync_device_interfaces_dry_run(self, nfclient):
        """Clean TEST_SYNC from spines then dry_run sync. The plan must list
        cleaned interfaces under 'create' and expose correct key/type structure."""
        self._cleanup(nfclient, self.SPINE_DEVICES)

        ret = self._sync(
            nfclient,
            self.SPINE_DEVICES,
            dry_run=True,
            with_approval=True,
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.SPINE_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no results for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.DRY_RUN_KEYS <= device_data.keys()
                ), f"{worker}:{device} dry-run result missing keys, got: {set(device_data)}"
                assert isinstance(
                    device_data["create"], list
                ), f"{worker}:{device} create not a list"
                assert isinstance(
                    device_data["delete"], list
                ), f"{worker}:{device} delete not a list"
                assert isinstance(
                    device_data["update"], dict
                ), f"{worker}:{device} update not a dict"
                assert isinstance(
                    device_data["in_sync"], list
                ), f"{worker}:{device} in_sync not a list"
                assert device_data[
                    "create"
                ], f"{worker}:{device} create list is empty after cleanup"

    # ------------------------------------------------------------------ #
    # Create scenarios                                                     #
    # ------------------------------------------------------------------ #

    def test_sync_device_interfaces_create(self, nfclient):
        """Clean TEST_SYNC from spine-2 then verify sync creates Loopback10
        (TEST_SYNC_LOOPBACK_IPV4) and Loopback11 (TEST_SYNC_LOOPBACK_IPV6) from live data.
        """
        self._cleanup(nfclient, ["fn-if-sp-2"])

        ret = self._sync(nfclient, ["fn-if-sp-2"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-2"]
            assert (
                "Loopback10" in device_data["created"]
            ), f"{worker} Loopback10 not in created list"
            assert (
                "Loopback11" in device_data["created"]
            ), f"{worker} Loopback11 not in created list"

        # Validate Loopback10 record in NetBox
        nb_lb10 = self._get_nb_intf(nfclient, "fn-if-sp-2", "Loopback10")
        assert nb_lb10 is not None, "Loopback10 not found in NetBox after sync"
        assert (
            nb_lb10.description == "TEST_SYNC_LOOPBACK_IPV4"
        ), f"Loopback10 description mismatch: got {nb_lb10.description!r}"
        assert (
            nb_lb10.type.value == "virtual"
        ), f"Loopback10 type mismatch: got {nb_lb10.type.value!r}"
        # Validate Loopback11 record in NetBox
        nb_lb11 = self._get_nb_intf(nfclient, "fn-if-sp-2", "Loopback11")
        assert nb_lb11 is not None, "Loopback11 not found in NetBox after sync"
        assert (
            nb_lb11.description == "TEST_SYNC_LOOPBACK_IPV6"
        ), f"Loopback11 description mismatch: got {nb_lb11.description!r}"
        assert (
            nb_lb11.type.value == "virtual"
        ), f"Loopback11 type mismatch: got {nb_lb11.type.value!r}"

    def test_sync_device_interfaces_create_in_single_item_batches(self, nfclient):
        """One-item batches account for every interface and create dependencies."""
        device = "fn-if-sp-1"
        self._cleanup(nfclient, [device])

        ret = self._sync(nfclient, [device], batch_size=1)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            actions = res["result"][device]
            accounted_for = set(
                actions["created"] + actions["updated"] + actions["in_sync"]
            )
            assert self.TEST_SYNC_INTERFACES <= accounted_for
            assert {"Port-Channel41", "Ethernet6", "Ethernet7", "Ethernet9.610"} <= set(
                actions["created"]
            )

        for name in self.TEST_SYNC_INTERFACES:
            assert self._get_nb_intf(nfclient, device, name) is not None, name
        assert self._get_nb_intf(nfclient, device, "Ethernet9.610").parent.name == (
            "Ethernet9"
        )
        assert self._get_nb_intf(nfclient, device, "Ethernet6").lag.name == (
            "Port-Channel41"
        )

    def test_sync_device_interfaces_fills_missing_values_from_status(self, nfclient):
        """Use FakeNOS operational output to fill values absent from config."""
        device = "fn-if-sp-1"
        interface = "Ethernet8"
        delete_interfaces(nfclient, device, interface)

        ret = self._sync(nfclient, [device], filter_by_name=interface)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            assert interface in res["result"][device]["created"]

        nb_interface = self._get_nb_intf(nfclient, device, interface)
        assert nb_interface.mtu == 9214
        assert nb_interface.speed == 1_000_000
        assert nb_interface.duplex.value == "full"

        ret = self._sync(nfclient, [device], filter_by_name=interface, dry_run=True)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            assert interface in res["result"][device]["in_sync"]
            assert interface not in res["result"][device]["update"]

    def test_sync_device_interfaces_create_child(self, nfclient):
        """Clean TEST_SYNC from spine-1 then verify sync creates Ethernet9.610
        (sub-interface, description TEST_SYNC_SUBINTERFACE) as a child of Ethernet9."""
        self._cleanup(nfclient, ["fn-if-sp-1"])

        ret = self._sync(nfclient, ["fn-if-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-1"]
            assert (
                "Ethernet9.610" in device_data["created"]
            ), f"{worker} Ethernet9.610 (child interface) not in created list"

        # Validate Ethernet9.610 record in NetBox
        nb_subif = self._get_nb_intf(nfclient, "fn-if-sp-1", "Ethernet9.610")
        assert nb_subif is not None, "Ethernet9.610 not found in NetBox after sync"
        assert (
            nb_subif.description == "TEST_SYNC_SUBINTERFACE"
        ), f"Ethernet9.610 description mismatch: got {nb_subif.description!r}"
        assert (
            nb_subif.type.value == "virtual"
        ), f"Ethernet9.610 type mismatch: got {nb_subif.type.value!r}"
        assert (
            nb_subif.parent is not None and nb_subif.parent.name == "Ethernet9"
        ), f"Ethernet9.610 parent mismatch: got {nb_subif.parent!r}"
        assert nb_subif.mtu is None, "Operational MTU 0 must not be synced to NetBox"

    def test_sync_device_interfaces_preserves_mtu_and_speed(
        self, nfclient: Any
    ) -> None:
        """Do not replace NetBox values with zero values from live data."""
        device = "fn-if-sp-1"
        interface = "Ethernet9.610"
        self._cleanup(nfclient, [device])
        self._sync(nfclient, [device])

        intf_id = self._get_intf_id(nfclient, device, interface)
        self._patch_intf(nfclient, intf_id, {"mtu": 9100, "speed": 1_000_000})

        ret = self._sync(nfclient, [device], filter_by_name=interface)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            assert interface in res["result"][device]["in_sync"]

        nb_interface = self._get_nb_intf(nfclient, device, interface)
        assert nb_interface.mtu == 9100
        assert nb_interface.speed == 1_000_000

    def test_sync_device_interfaces_create_lag_with_members(self, nfclient):
        """Clean TEST_SYNC from spine-1 then verify sync creates Port-Channel41 (LAG)
        and its member interfaces Ethernet6 (TEST_SYNC_LAG_MEMBER_A) and
        Ethernet7 (TEST_SYNC_LAG_MEMBER_B)."""
        self._cleanup(nfclient, ["fn-if-sp-1"])

        ret = self._sync(nfclient, ["fn-if-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-1"]
            assert (
                "Port-Channel41" in device_data["created"]
            ), f"{worker} Port-Channel41 LAG not in created list"
            assert (
                "Ethernet6" in device_data["created"]
            ), f"{worker} Ethernet6 LAG member not in created list"
            assert (
                "Ethernet7" in device_data["created"]
            ), f"{worker} Ethernet7 LAG member not in created list"

        # Validate Port-Channel41 record in NetBox
        nb_lag = self._get_nb_intf(nfclient, "fn-if-sp-1", "Port-Channel41")
        assert nb_lag is not None, "Port-Channel41 not found in NetBox after sync"
        assert (
            nb_lag.description == "TEST_SYNC_LAG_TRUNK"
        ), f"Port-Channel41 description mismatch: got {nb_lag.description!r}"
        assert (
            nb_lag.type.value == "lag"
        ), f"Port-Channel41 type mismatch: got {nb_lag.type.value!r}"
        assert nb_lag.mode.value == "tagged"
        assert list(nb_lag.tagged_vlans) == []
        # Validate LAG member Ethernet6
        nb_eth6 = self._get_nb_intf(nfclient, "fn-if-sp-1", "Ethernet6")
        assert nb_eth6 is not None, "Ethernet6 not found in NetBox after sync"
        assert (
            nb_eth6.description == "TEST_SYNC_LAG_MEMBER_A"
        ), f"Ethernet6 description mismatch: got {nb_eth6.description!r}"
        assert (
            nb_eth6.lag is not None and nb_eth6.lag.name == "Port-Channel41"
        ), f"Ethernet6 lag association mismatch: got {nb_eth6.lag!r}"
        # Validate LAG member Ethernet7
        nb_eth7 = self._get_nb_intf(nfclient, "fn-if-sp-1", "Ethernet7")
        assert nb_eth7 is not None, "Ethernet7 not found in NetBox after sync"
        assert (
            nb_eth7.description == "TEST_SYNC_LAG_MEMBER_B"
        ), f"Ethernet7 description mismatch: got {nb_eth7.description!r}"
        assert (
            nb_eth7.lag is not None and nb_eth7.lag.name == "Port-Channel41"
        ), f"Ethernet7 lag association mismatch: got {nb_eth7.lag!r}"

    def test_sync_device_interfaces_does_not_assign_vrf(self, nfclient):
        """VRF assignments are owned by sync_vrfs."""
        device = "fn-if-sp-1"
        interface = "Ethernet4.101"
        delete_interfaces(nfclient, device, interface)

        try:
            ret = self._sync(nfclient, [device], filter_by_name=interface)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                assert interface in res["result"][device]["created"]
            assert self._get_nb_intf(nfclient, device, interface).vrf is None
        finally:
            delete_interfaces(nfclient, device, interface)

    # ------------------------------------------------------------------ #
    # Update scenarios                                                   #
    # ------------------------------------------------------------------ #

    def test_sync_device_interfaces_updates_mode_without_vlans(
        self, nfclient: Any
    ) -> None:
        """Reconcile live mode without managing interface VLAN assignments."""
        device = "fn-if-sp-1"
        interface = "Ethernet8"
        self._cleanup(nfclient, [device])

        setup = self._sync(nfclient, [device], filter_by_name=interface)
        for worker, res in setup.items():
            assert not res["failed"], f"{worker} failed - {res}"
            assert interface in res["result"][device]["created"]

        nb_interface = self._get_nb_intf(nfclient, device, interface)
        assert nb_interface.mode.value == "access"
        assert nb_interface.untagged_vlan is None
        assert list(nb_interface.tagged_vlans) == []

        self._patch_intf(nfclient, nb_interface.id, {"mode": "tagged"})
        ret = self._sync(nfclient, [device], filter_by_name=interface)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            changes = res["diff"][device]["update"][interface]
            assert changes["mode"] == {
                "old_value": "tagged",
                "new_value": "access",
            }
            assert "untagged_vlan" not in changes
            assert "tagged_vlans" not in changes

        nb_interface = self._get_nb_intf(nfclient, device, interface)
        assert nb_interface.mode.value == "access"
        assert nb_interface.untagged_vlan is None
        assert list(nb_interface.tagged_vlans) == []

    def test_sync_device_interfaces_clears_vlans_when_mode_is_none(
        self, nfclient: Any
    ) -> None:
        """Clear both VLAN relationships when live state removes interface mode."""
        device = "fn-if-sp-1"
        name = "TEST_SYNC_MODE_CLEAR"
        nb = get_pynetbox(nfclient)
        group = None
        interface = None
        vlans = []
        try:
            group = nb.ipam.vlan_groups.create(
                name="NORFAB INTERFACE MODE CLEAR", slug="norfab-interface-mode-clear"
            )
            for vid in (3981, 3982):
                vlans.append(
                    nb.ipam.vlans.create(
                        name=f"NORFAB INTERFACE MODE CLEAR {vid}",
                        vid=vid,
                        group=group.id,
                    )
                )
            interface = nb.dcim.interfaces.create(
                device=nb.dcim.devices.get(name=device).id,
                name=name,
                type="1000base-t",
                mode="tagged",
                untagged_vlan=vlans[0].id,
                tagged_vlans=[vlans[1].id],
            )
            kwargs = {
                "filter_by_name": name,
                "interface_map": [
                    {
                        "device_name": device,
                        "device_type": "*",
                        "match": "Loopback10",
                        "replace": name,
                    }
                ],
            }
            preview = self._sync(nfclient, [device], dry_run=True, **kwargs)
            assert preview
            for res in preview.values():
                assert not res["failed"] and not res["errors"], res
                assert res["result"][device]["update"][name]["mode"] == {
                    "old_value": "tagged",
                    "new_value": None,
                }
            unchanged = nb.dcim.interfaces.get(interface.id)
            assert unchanged.untagged_vlan.id == vlans[0].id
            assert [v.id for v in unchanged.tagged_vlans] == [vlans[1].id]

            result = self._sync(nfclient, [device], **kwargs)
            assert result
            for res in result.values():
                assert not res["failed"] and not res["errors"], res
                assert name in res["result"][device]["updated"]
            updated = nb.dcim.interfaces.get(interface.id)
            assert not updated.mode
            assert updated.untagged_vlan is None
            assert list(updated.tagged_vlans) == []
        finally:
            if interface is not None:
                interface.delete()
            for vlan in vlans:
                vlan.delete()
            if group is not None:
                group.delete()

    def test_sync_device_interfaces_updates_other_to_virtual_by_default(self, nfclient):
        """The default policy repairs a logical interface stored as ``other``."""
        device = "fn-if-sp-2"
        interface = "Loopback10"
        self._cleanup(nfclient, [device])
        setup = self._sync(nfclient, [device])
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"

        intf_id = self._get_intf_id(nfclient, device, interface)
        self._patch_intf(nfclient, intf_id, {"type": "other"})

        ret = self._sync(nfclient, [device])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            type_diff = res["diff"][device]["update"][interface]["type"]
            assert type_diff == {"old_value": "other", "new_value": "virtual"}
            assert interface in res["result"][device]["updated"]

        assert self._get_nb_intf(nfclient, device, interface).type.value == "virtual"

    def test_sync_device_interfaces_rejects_cabled_interface_becoming_virtual(
        self, nfclient
    ):
        """A connected cable prevents an interface transition to ``virtual``."""
        device = "fn-if-sp-2"
        interface = "Loopback10"
        peer_name = "TEST_SYNC_CABLE_PEER"
        nb = get_pynetbox(nfclient)
        cable = None
        peer = None

        self._cleanup(nfclient, [device])
        setup = self._sync(nfclient, [device])
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"

        nb_interface = self._get_nb_intf(nfclient, device, interface)
        self._patch_intf(nfclient, nb_interface.id, {"type": "other"})
        try:
            peer = nb.dcim.interfaces.create(
                device=nb_interface.device.id,
                name=peer_name,
                type="other",
            )
            cable = nb.dcim.cables.create(
                a_terminations=[
                    {"object_type": "dcim.interface", "object_id": nb_interface.id}
                ],
                b_terminations=[
                    {"object_type": "dcim.interface", "object_id": peer.id}
                ],
                status="connected",
            )

            ret = self._sync(nfclient, [device], filter_by_name=interface)
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert not res["failed"], f"{worker} failed - {res}"
                assert any(
                    f"{device}:{interface} - cannot transition interface type "
                    "from other to virtual while a cable is connected" in error
                    for error in res["errors"]
                )
                assert interface in res["result"][device]["in_sync"]
                assert interface not in res["result"][device]["updated"]

            assert self._get_nb_intf(nfclient, device, interface).type.value == "other"
        finally:
            if cable:
                cable.delete()
            if peer:
                peer.delete()
            restore = self._sync(nfclient, [device], filter_by_name=interface)
            for worker, res in restore.items():
                assert not res[
                    "failed"
                ], f"Restore sync failed for {worker}: {res['errors']}"

    def test_sync_device_interfaces_does_not_replace_physical_type_with_other(
        self, nfclient
    ):
        """A physical NetBox type survives the parser's ``other`` fallback."""
        device = "fn-if-sp-1"
        interface = "Ethernet2"
        nb_interface = self._get_nb_intf(nfclient, device, interface)
        self._patch_intf(nfclient, nb_interface.id, {"type": "1000base-t"})

        ret = self._sync(
            nfclient,
            [device],
            dry_run=True,
            filter_by_name=interface,
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert not res["failed"], f"{worker} failed - {res}"
            field_diff = res["result"][device]["update"].get(interface, {})
            assert "type" not in field_diff
            assert interface in res["result"][device]["in_sync"]

        assert self._get_nb_intf(nfclient, device, interface).type.value == "1000base-t"

    def test_sync_device_interfaces_does_not_parent_physical_interface(self, nfclient):
        """A physical NetBox type prevents a parsed parent assignment."""
        device = "fn-if-sp-1"
        interface = "Ethernet9.610"
        delete_interfaces(nfclient, device, interface)

        try:
            setup = self._sync(nfclient, [device], filter_by_name=interface)
            for worker, res in setup.items():
                assert not res["failed"], f"Setup sync failed for {worker}: {res}"

            nb_interface = self._get_nb_intf(nfclient, device, interface)
            self._patch_intf(
                nfclient,
                nb_interface.id,
                {"type": "1000base-t", "parent": None},
            )

            ret = self._sync(
                nfclient,
                [device],
                dry_run=True,
                filter_by_name=interface,
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert not res["failed"], f"{worker} failed - {res}"
                field_diff = res["result"][device]["update"].get(interface, {})
                assert "type" not in field_diff
                assert "parent" not in field_diff
                assert interface in res["result"][device]["in_sync"]

            nb_interface = self._get_nb_intf(nfclient, device, interface)
            assert nb_interface.type.value == "1000base-t"
            assert nb_interface.parent is None
        finally:
            delete_interfaces(nfclient, device, interface)

    def test_sync_device_interfaces_can_disable_safe_type_updates(self, nfclient):
        """``update_type=False`` suppresses an otherwise safe type transition."""
        device = "fn-if-sp-2"
        interface = "Loopback10"
        self._cleanup(nfclient, [device])
        setup = self._sync(nfclient, [device])
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"

        intf_id = self._get_intf_id(nfclient, device, interface)
        self._patch_intf(nfclient, intf_id, {"type": "other"})
        try:
            ret = self._sync(
                nfclient,
                [device],
                dry_run=True,
                filter_by_name=interface,
                update_type=False,
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert not res["failed"], f"{worker} failed - {res}"
                field_diff = res["result"][device]["update"].get(interface, {})
                assert "type" not in field_diff
                assert interface in res["result"][device]["in_sync"]
            assert self._get_nb_intf(nfclient, device, interface).type.value == "other"
        finally:
            restore = self._sync(nfclient, [device], filter_by_name=interface)
            for worker, res in restore.items():
                assert not res[
                    "failed"
                ], f"Restore sync failed for {worker}: {res['errors']}"

    def test_sync_device_interfaces_update_description(self, nfclient):
        """Clean TEST_SYNC for spine-2, run sync to create Loopback10 with the
        correct description, then corrupt it and verify sync restores it.
        Field-level diff must be present in res['diff']."""
        self._cleanup(nfclient, ["fn-if-sp-2"])

        # Create correct NB state from live data
        setup = self._sync(nfclient, ["fn-if-sp-2"])
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"
            assert (
                "Loopback10" in res["result"]["fn-if-sp-2"]["created"]
            ), f"{worker} Loopback10 not created during setup"

        # Corrupt two descriptions to exercise multiple one-item update batches.
        for name in ("Loopback10", "Loopback11"):
            intf_id = self._get_intf_id(nfclient, "fn-if-sp-2", name)
            self._patch_intf(nfclient, intf_id, {"description": "corrupted-by-test"})

        ret = self._sync(nfclient, ["fn-if-sp-2"], batch_size=1)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-2"]
            assert (
                "Loopback10" in device_data["updated"]
            ), f"{worker} Loopback10 not in updated list after description corruption"
            assert "Loopback11" in device_data["updated"]
            assert "fn-if-sp-2" in res["diff"], f"{worker} diff not populated"
            assert (
                "Loopback10" in res["diff"]["fn-if-sp-2"]["update"]
            ), f"{worker} Loopback10 field diff missing"
            assert (
                "description" in res["diff"]["fn-if-sp-2"]["update"]["Loopback10"]
            ), f"{worker} description field missing from diff"

        # Validate description restored in NetBox
        nb_lb10 = self._get_nb_intf(nfclient, "fn-if-sp-2", "Loopback10")
        assert nb_lb10 is not None, "Loopback10 not found in NetBox after sync"
        assert (
            nb_lb10.description == "TEST_SYNC_LOOPBACK_IPV4"
        ), f"Loopback10 description not restored in NetBox: got {nb_lb10.description!r}"
        assert self._get_nb_intf(nfclient, "fn-if-sp-2", "Loopback11").description == (
            "TEST_SYNC_LOOPBACK_IPV6"
        )

    # ------------------------------------------------------------------ #
    # Delete scenarios                                                     #
    # ------------------------------------------------------------------ #

    def test_sync_device_interfaces_delete(self, nfclient):
        """Delete two stray interfaces using one-item bulk requests."""
        strays = ("TestSyncStrayInterface", "TestSyncStrayInterface2")
        for stray in strays:
            delete_interfaces(nfclient, "fn-if-sp-1", stray)

            nfclient.run_job(
                "netbox",
                "create_device_interfaces",
                workers="any",
                kwargs={
                    "devices": ["fn-if-sp-1"],
                    "interface_name": stray,
                    "interface_type": "virtual",
                },
            )

        ret = self._sync(nfclient, ["fn-if-sp-1"], process_deletions=True, batch_size=1)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-1"]
            for stray in strays:
                assert (
                    stray in device_data["deleted"]
                ), f"{worker} did not delete {stray}"

        for stray in strays:
            assert self._get_nb_intf(nfclient, "fn-if-sp-1", stray) is None

    def test_sync_device_interfaces_no_deletions_by_default(self, nfclient):
        """A stray interface in NetBox must NOT be deleted when process_deletions is
        omitted (defaults to False)."""
        stray = "TestSyncStrayNoDelete"
        delete_interfaces(nfclient, "fn-if-sp-1", stray)

        nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-if-sp-1"],
                "interface_name": stray,
                "interface_type": "virtual",
            },
        )

        ret = self._sync(
            nfclient, ["fn-if-sp-1"]
        )  # process_deletions defaults to False
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                stray not in res["result"]["fn-if-sp-1"]["deleted"]
            ), f"{worker} stray interface {stray!r} was deleted but process_deletions=False"

        # Cleanup
        delete_interfaces(nfclient, "fn-if-sp-1", stray)

    def test_sync_device_interfaces_filter_excludes_from_deletion(self, nfclient):
        """Interface whose description does NOT match filter_by_description must
        not be deleted even when process_deletions=True.

        Setup: create a stray interface with description 'NOT_TEST_SYNC_DESCRIPTION'.
        Sync with process_deletions=True and filter_by_description='TEST_SYNC_*'.
        The stray must remain untouched because it is outside the filter scope."""
        device = "fn-if-sp-1"
        stray = "TestSyncStrayNoMatchFilter"
        delete_interfaces(nfclient, device, stray)

        nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": [device],
                "interface_name": stray,
                "interface_type": "virtual",
                "description": "NOT_TEST_SYNC_DESCRIPTION",
            },
        )

        ret = self._sync(
            nfclient,
            [device],
            process_deletions=True,
            filter_by_description="TEST_SYNC_*",
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"][device]
            assert (
                stray not in device_data["deleted"]
            ), f"{worker} interface {stray!r} with non-matching description was deleted"

        # Validate stray still exists in NetBox
        nb_stray = self._get_nb_intf(nfclient, device, stray)
        assert nb_stray is not None, (
            f"Interface {stray!r} was removed from NetBox even though its description "
            f"did not match filter_by_description='TEST_SYNC_*'"
        )

        # Cleanup
        delete_interfaces(nfclient, device, stray)

    def test_sync_device_interfaces_filter_deletes_only_matching(self, nfclient):
        """Only the interface matching filter_by_description AND absent from live
        data is deleted.  Interfaces outside the filter scope are not touched.

        Setup:
        - clean all TEST_SYNC interfaces from spine-1
        - run a setup sync to populate NB with the live TEST_SYNC set
        - create an extra stray with description 'TEST_SYNC_STRAY_DELETE'
          (matches filter, no live counterpart -> must be deleted)
        - create a second stray with description 'PERMANENT_STRAY'
          (does not match filter -> must survive)

        Assert: stray deleted, permanent_stray kept, Loopback0 untouched."""
        device = "fn-if-sp-1"
        stray_match = "TestSyncStrayMatchFilter"
        stray_no_match = "TestSyncStrayPermanent"
        delete_interfaces(nfclient, device, stray_match)
        delete_interfaces(nfclient, device, stray_no_match)
        self._cleanup(nfclient, [device])

        # Populate NB with live TEST_SYNC interfaces
        setup = self._sync(nfclient, [device])
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"

        # Stray that matches filter but has no live counterpart
        nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": [device],
                "interface_name": stray_match,
                "interface_type": "virtual",
                "description": "TEST_SYNC_STRAY_DELETE",
            },
        )
        # Stray whose description does not match the filter
        nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": [device],
                "interface_name": stray_no_match,
                "interface_type": "virtual",
                "description": "PERMANENT_STRAY",
            },
        )

        ret = self._sync(
            nfclient,
            [device],
            process_deletions=True,
            filter_by_description="TEST_SYNC_*",
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"][device]
            # Matching stray must be deleted
            assert (
                stray_match in device_data["deleted"]
            ), f"{worker} matching stray {stray_match!r} not deleted"
            # Non-matching stray must not be deleted
            assert (
                stray_no_match not in device_data["deleted"]
            ), f"{worker} non-matching stray {stray_no_match!r} was deleted"
            # Permanent non-TEST_SYNC fixture must not be deleted
            assert (
                "Loopback0" not in device_data["deleted"]
            ), f"{worker} Loopback0 was incorrectly deleted"

        # Validate in NetBox
        nb_match = self._get_nb_intf(nfclient, device, stray_match)
        assert (
            nb_match is None
        ), f"Matching stray {stray_match!r} still exists in NetBox after deletion"
        nb_no_match = self._get_nb_intf(nfclient, device, stray_no_match)
        assert (
            nb_no_match is not None
        ), f"Non-matching stray {stray_no_match!r} was removed from NetBox unexpectedly"
        nb_lb0 = self._get_nb_intf(nfclient, device, "Loopback0")
        assert nb_lb0 is not None, "Loopback0 was incorrectly deleted from NetBox"

        # Cleanup
        delete_interfaces(nfclient, device, stray_no_match)

    # ------------------------------------------------------------------ #
    # Edge-case / filtering scenarios                                      #
    # ------------------------------------------------------------------ #

    def test_sync_device_interfaces_non_existing_device(self, nfclient):
        """Sync of a device not in NetBox should report an error."""
        ret = self._sync(nfclient, ["nonexistent-device-12345"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert (
                len(res["errors"]) > 0
            ), f"{worker} should have errors for nonexistent device"

    def test_sync_device_interfaces_disabled_interface(self, nfclient):
        """fn-if-lf-2 Ethernet5 is shutdown (enabled=False) in live data.
        Clean TEST_SYNC interfaces first, then dry_run sync must include Ethernet5
        in the plan (in create, update, or in_sync)."""
        self._cleanup(nfclient, ["fn-if-lf-2"])

        ret = self._sync(nfclient, ["fn-if-lf-2"], dry_run=True)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-lf-2"]
            all_tracked = (
                device_data["create"]
                + list(device_data["update"].keys())
                + device_data["in_sync"]
                + device_data["delete"]
            )
            assert (
                "Ethernet5" in all_tracked
            ), f"{worker} Ethernet5 not tracked in dry-run plan for fn-if-lf-2"

    def test_sync_device_interfaces_filter_by_name(self, nfclient):
        """Clean TEST_SYNC from spine-1 then run dry_run with filter_by_name='Loopback*'.
        Non-loopback interfaces must not appear in the plan. Loopback10 and Loopback11
        (cleaned) must appear in create."""
        self._cleanup(nfclient, ["fn-if-sp-1"])

        ret = self._sync(
            nfclient, ["fn-if-sp-1"], dry_run=True, filter_by_name="Loopback*"
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-1"]
            all_names = (
                device_data["create"]
                + list(device_data["update"].keys())
                + device_data["in_sync"]
                + device_data["delete"]
            )
            non_loopback = [n for n in all_names if not n.startswith("Loopback")]
            assert (
                not non_loopback
            ), f"{worker} non-loopback interfaces leaked through filter_by_name: {non_loopback}"
            # Cleaned TEST_SYNC loopbacks must appear in create
            assert (
                "Loopback10" in device_data["create"]
            ), f"{worker} Loopback10 not in create after cleanup + filter_by_name='Loopback*'"
            assert (
                "Loopback11" in device_data["create"]
            ), f"{worker} Loopback11 not in create after cleanup + filter_by_name='Loopback*'"

    def test_sync_device_interfaces_interface_map(self, nfclient):
        """Apply the first matching rename rule before filtering and comparison."""
        device = "fn-if-sp-1"
        mapped_name = "NetBoxLoopback10"
        interface_map = [
            {
                "device_name": "fn-if-lf-*",
                "device_type": "Arista *",
                "match": "Loopback",
                "replace": "WrongDevice",
            },
            {
                "device_name": "fn-if-sp-*",
                "device_type": "Wrong Model",
                "match": "Loopback",
                "replace": "WrongDeviceType",
            },
            {
                "device_name": "fn-if-sp-*",
                "device_type": "Arista *",
                "match": "Loopback",
                "replace": "NetBoxLoopback",
            },
            {
                "device_name": "fn-if-sp-*",
                "device_type": "Arista *",
                "match": "Loopback",
                "replace": "LaterRule",
            },
        ]
        self._cleanup(nfclient, [device])
        delete_interfaces(nfclient, device, mapped_name)

        try:
            ret = self._sync(
                nfclient,
                [device],
                interface_map=interface_map,
                filter_by_name="NetBoxLoopback*",
                filter_by_description="TEST_SYNC_LOOPBACK_IPV4",
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                device_data = res["result"][device]
                assert mapped_name in device_data["created"]
                assert "Loopback10" not in device_data["created"]

            nb_interface = self._get_nb_intf(nfclient, device, mapped_name)
            assert nb_interface is not None
            assert nb_interface.description == "TEST_SYNC_LOOPBACK_IPV4"
            assert self._get_nb_intf(nfclient, device, "Loopback10") is None

            ret = self._sync(
                nfclient,
                [device],
                dry_run=True,
                interface_map=interface_map,
                filter_by_name="NetBoxLoopback*",
                filter_by_description="TEST_SYNC_LOOPBACK_IPV4",
            )
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                assert mapped_name in res["result"][device]["in_sync"]
        finally:
            delete_interfaces(nfclient, device, mapped_name)

    def test_sync_device_interfaces_interface_map_from_nf_url(
        self, nfclient: Any
    ) -> None:
        """Download interface rename rules from the test inventory."""
        device = "fn-if-sp-1"
        self._cleanup(nfclient, [device])

        ret = self._sync(
            nfclient,
            [device],
            dry_run=True,
            interface_map="nf://netbox/interface_map.yaml",
            filter_by_name="NetBoxLoopback*",
            filter_by_description="TEST_SYNC_LOOPBACK_IPV4",
        )

        for worker, res in ret.items():
            assert res["failed"] is False, f"{worker} failed - {res}"
            assert res["errors"] == [], f"{worker} returned errors - {res}"

    def test_sync_device_interfaces_empty_interface_map_from_nf_url(
        self, nfclient: Any
    ) -> None:
        """Treat an empty downloaded interface map as no mapping rules."""
        ret = self._sync(
            nfclient,
            ["fn-if-sp-1"],
            dry_run=True,
            interface_map="nf://netbox/interface_map_empty.yaml",
            filter_by_description="TEST_SYNC_*",
        )

        for worker, res in ret.items():
            assert res["failed"] is False, f"{worker} failed - {res}"
            assert res["errors"] == [], f"{worker} returned errors - {res}"

    def test_sync_device_interfaces_filter_by_description(self, nfclient):
        """Clean TEST_SYNC from spine-1 then run dry_run with filter_by_description='TEST_SYNC_*'.
        All known TEST_SYNC interfaces must appear in create (they were cleaned).
        Non-TEST_SYNC interfaces must not appear in the plan at all."""
        self._cleanup(nfclient, ["fn-if-sp-1"])

        ret = self._sync(
            nfclient,
            ["fn-if-sp-1"],
            dry_run=True,
            filter_by_description="TEST_SYNC_*",
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-if-sp-1"]
            all_names = (
                device_data["create"]
                + list(device_data["update"].keys())
                + device_data["in_sync"]
                + device_data["delete"]
            )
            # All TEST_SYNC interfaces must be in create (cleaned from NB above)
            missing = self.TEST_SYNC_INTERFACES - set(device_data["create"])
            assert (
                not missing
            ), f"{worker} TEST_SYNC interfaces missing from create: {missing}"
            # Non-TEST_SYNC permanent fixtures must not appear
            non_test_sync = {"Loopback0", "Loopback123", "Ethernet1", "Ethernet2"}
            leaked = non_test_sync & set(all_names)
            assert (
                not leaked
            ), f"{worker} non-TEST_SYNC interfaces leaked through filter_by_description: {leaked}"

    def test_sync_device_interfaces_diff_populated(self, nfclient):
        """Corrupt Ethernet2 description (permanent non-TEST_SYNC fixture) on spine-1
        and verify res['diff'] carries field-level change details after sync."""
        # Ethernet2 is a permanent fixture - no cleanup needed
        intf_id = self._get_intf_id(nfclient, "fn-if-sp-1", "Ethernet2")
        self._patch_intf(nfclient, intf_id, {"description": "diff-test-corruption"})

        ret = self._sync(nfclient, ["fn-if-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert "fn-if-sp-1" in res["diff"], f"{worker} diff not populated"
            assert (
                "Ethernet2" in res["diff"]["fn-if-sp-1"]["update"]
            ), f"{worker} Ethernet2 missing from diff"
            intf_diff = res["diff"]["fn-if-sp-1"]["update"]["Ethernet2"]
            assert (
                "description" in intf_diff
            ), f"{worker} description field missing from diff"
            assert (
                intf_diff["description"]["old_value"] == "diff-test-corruption"
            ), f"{worker} unexpected old_value in diff: {intf_diff['description']}"

    def test_sync_device_interfaces_with_branch(self, nfclient):
        """Clean TEST_SYNC from spines, delete the branch, then sync into a new branch.
        Result must carry live-run keys and at least one interface must be created."""
        delete_branch("update_interfaces_branch_1", nfclient)
        self._cleanup(nfclient, self.SPINE_DEVICES)

        ret = self._sync(
            nfclient,
            self.SPINE_DEVICES,
            branch="update_interfaces_branch_1",
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.SPINE_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no results for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.LIVE_RUN_KEYS <= device_data.keys()
                ), f"{worker}:{device} missing keys in branch-run result"


@pytest.mark.netbox_create_device_interfaces
class TestCreateDeviceInterfaces:
    OWNED_INTERFACES = {
        "fn-ceos-sp-1": {
            "TestInterface1",
            "TestInterface2",
            "Loopback1",
            "Loopback2",
            "Loopback3",
            "ge-0/0/0",
            "ge-0/0/1",
            "xe-0/0/0",
            "xe-0/0/1",
            "TestIntf1",
            "TestIntf2",
            "TestExisting",
            "TestDryRun",
            "TestBranch",
        },
        "fn-ceos-sp-2": {"TestInterface2"},
    }

    @pytest.fixture(autouse=True)
    def cleanup_owned_interfaces(self, netbox):
        """Remove only interface records reserved for this test class."""

        def cleanup():
            for device, names in self.OWNED_INTERFACES.items():
                for interface in list(netbox.dcim.interfaces.filter(device=device)):
                    if interface.name in names:
                        interface.delete()

        cleanup()
        try:
            yield
        finally:
            cleanup()

    def test_create_device_interfaces_single(self, nfclient):
        """Test creating a single interface on a device"""
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestInterface1")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "TestInterface1",
                "interface_type": "virtual",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                "TestInterface1" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create TestInterface1"

    def test_create_device_interfaces_multiple_devices(self, nfclient):
        """Test creating interfaces on multiple devices"""
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestInterface2")
        delete_interfaces(nfclient, "fn-ceos-sp-2", "TestInterface2")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1", "fn-ceos-sp-2"],
                "interface_name": "TestInterface2",
                "interface_type": "virtual",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                "fn-ceos-sp-2" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-2"
            assert (
                "TestInterface2" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create TestInterface2 on fn-ceos-sp-1"
            assert (
                "TestInterface2" in res["result"]["fn-ceos-sp-2"]["created"]
            ), f"{worker} did not create TestInterface2 on fn-ceos-sp-2"

    def test_create_device_interfaces_with_range_numeric(self, nfclient):
        """Test creating interfaces with numeric range expansion"""
        for i in range(1, 4):
            delete_interfaces(nfclient, "fn-ceos-sp-1", f"Loopback{i}")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "Loopback[1-3]",
                "interface_type": "virtual",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                len(res["result"]["fn-ceos-sp-1"]["created"]) == 3
            ), f"{worker} did not create 3 interfaces"
            assert (
                "Loopback1" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create Loopback1"
            assert (
                "Loopback2" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create Loopback2"
            assert (
                "Loopback3" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create Loopback3"

    def test_create_device_interfaces_with_range_list(self, nfclient):
        """Test creating interfaces with comma-separated list expansion"""
        delete_interfaces(nfclient, "fn-ceos-sp-1", "ge-0/0/0")
        delete_interfaces(nfclient, "fn-ceos-sp-1", "xe-0/0/0")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "[ge,xe]-0/0/0",
                "interface_type": "1000base-t",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                len(res["result"]["fn-ceos-sp-1"]["created"]) == 2
            ), f"{worker} did not create 2 interfaces"
            assert (
                "ge-0/0/0" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create ge-0/0/0"
            assert (
                "xe-0/0/0" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create xe-0/0/0"

    def test_create_device_interfaces_with_multiple_ranges(self, nfclient):
        """Test creating interfaces with multiple range patterns"""
        for prefix in ["ge", "xe"]:
            for i in range(0, 2):
                delete_interfaces(nfclient, "fn-ceos-sp-1", f"{prefix}-0/0/{i}")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "[ge,xe]-0/0/[0-1]",
                "interface_type": "1000base-t",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                len(res["result"]["fn-ceos-sp-1"]["created"]) == 4
            ), f"{worker} did not create 4 interfaces"
            assert "ge-0/0/0" in res["result"]["fn-ceos-sp-1"]["created"]
            assert "ge-0/0/1" in res["result"]["fn-ceos-sp-1"]["created"]
            assert "xe-0/0/0" in res["result"]["fn-ceos-sp-1"]["created"]
            assert "xe-0/0/1" in res["result"]["fn-ceos-sp-1"]["created"]

    def test_create_device_interfaces_multiple_names_list(self, nfclient):
        """Test creating multiple interfaces passed as a list"""
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestIntf1")
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestIntf2")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": ["TestIntf1", "TestIntf2"],
                "interface_type": "virtual",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                len(res["result"]["fn-ceos-sp-1"]["created"]) == 2
            ), f"{worker} did not create 2 interfaces"
            assert "TestIntf1" in res["result"]["fn-ceos-sp-1"]["created"]
            assert "TestIntf2" in res["result"]["fn-ceos-sp-1"]["created"]

    def test_create_device_interfaces_skip_existing(self, nfclient):
        """Test that existing interfaces are skipped"""
        # First create the interface
        ret1 = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "TestExisting",
                "interface_type": "virtual",
            },
        )

        # Try to create it again
        ret2 = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "TestExisting",
                "interface_type": "virtual",
            },
        )

        pprint.pprint(ret2)
        for worker, res in ret2.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                "TestExisting" in res["result"]["fn-ceos-sp-1"]["skipped"]
            ), f"{worker} did not skip existing TestExisting interface"
            assert (
                len(res["result"]["fn-ceos-sp-1"]["created"]) == 0
            ), f"{worker} should not have created any interfaces"

        # Cleanup
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestExisting")

    def test_create_device_interfaces_dry_run(self, nfclient):
        """Test dry run mode"""
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestDryRun")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "TestDryRun",
                "interface_type": "virtual",
                "dry_run": True,
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                "TestDryRun" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not mark TestDryRun for creation in dry run"

        # Verify interface was not actually created
        resp_get = nfclient.run_job(
            "netbox",
            "rest",
            workers="any",
            kwargs={
                "method": "get",
                "api": "/dcim/interfaces/",
                "params": {"device": "fn-ceos-sp-1", "name": "TestDryRun"},
            },
        )
        worker, interfaces = tuple(resp_get.items())[0]
        assert (
            len(interfaces["result"]["results"]) == 0
        ), "Interface should not exist after dry run"

    def test_create_device_interfaces_with_branch(self, nfclient):
        """Test creating interfaces with a branch"""
        delete_branch("create_interfaces_branch_1", nfclient)
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestBranch")

        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["fn-ceos-sp-1"],
                "interface_name": "TestBranch",
                "interface_type": "virtual",
                "branch": "create_interfaces_branch_1",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                "fn-ceos-sp-1" in res["result"]
            ), f"{worker} returned no results for fn-ceos-sp-1"
            assert (
                "TestBranch" in res["result"]["fn-ceos-sp-1"]["created"]
            ), f"{worker} did not create TestBranch"

        # Cleanup
        delete_interfaces(nfclient, "fn-ceos-sp-1", "TestBranch")
        delete_branch("create_interfaces_branch_1", nfclient)

    def test_create_device_interfaces_non_existing_device(self, nfclient):
        """Test handling of non-existing device"""
        ret = nfclient.run_job(
            "netbox",
            "create_device_interfaces",
            workers="any",
            kwargs={
                "devices": ["nonexistent-device-12345"],
                "interface_name": "TestInterface",
                "interface_type": "virtual",
            },
        )

        pprint.pprint(ret)
        for worker, res in ret.items():
            assert len(res["errors"]) > 0, f"{worker} should have errors"
