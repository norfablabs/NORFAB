import ipaddress
import pprint
import random
from typing import Any

import pytest

from norfab.workers.netbox_worker.ip_tasks import resolve_ip_role
from norfab.workers.netbox_worker.netbox_models import SyncDeviceIpInput

try:
    from tests.services.netbox.common import (
        delete_branch,
        delete_interfaces_with_description,
        delete_ips,
        delete_prefixes_within,
        delete_test_sync_ips,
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
        delete_branch,
        delete_interfaces_with_description,
        delete_ips,
        delete_prefixes_within,
        delete_test_sync_ips,
        get_nb_version,
        get_pynetbox,
    )

pytestmark = pytest.mark.netbox


@pytest.mark.netbox_move_ip
class TestMoveIP:
    def test_move_in_netbox(self, nfclient: Any) -> None:
        """Preview, apply, and repeat a dual-stack task move on owned interfaces."""
        nb = get_pynetbox(nfclient)
        name = "NORFAB-MOVE-IP"
        addresses = ["198.18.233.10/24", "2001:db8:233::10/64"]
        source = nb.dcim.devices.get(name="fceos4")
        target = nb.dcim.devices.get(name="fceos5")
        assert (
            source is not None and target is not None
        ), "move test seed devices are missing"
        for owner in (source, target):
            if nb.dcim.interfaces.get(device_id=owner.id, name=name):
                pytest.fail("move test interface already exists")
        for address in addresses:
            if list(nb.ipam.ip_addresses.filter(address=address)):
                pytest.fail("move test address already exists")
        interfaces, ips = [], []
        try:
            for owner in (source, target):
                interfaces.append(
                    nb.dcim.interfaces.create(
                        device=owner.id, name=name, type="virtual"
                    )
                )
            for address in addresses:
                ips.append(
                    nb.ipam.ip_addresses.create(
                        address=address,
                        assigned_object_type="dcim.interface",
                        assigned_object_id=interfaces[0].id,
                        description=name,
                    )
                )
            kwargs = dict(
                from_device=source.name,
                from_interface=name,
                device=target.name,
                interface=name,
            )
            for dry_run in (True, False):
                task = "move_ip"
                task_kwargs = {**kwargs, "dry_run": dry_run}
                response = nfclient.run_job(
                    "netbox", task, workers="any", kwargs=task_kwargs
                )
                result = next(iter(response.values()))
                assert not result["failed"], result
                for ip in ips:
                    actual = nb.ipam.ip_addresses.get(id=ip.id)
                    assert (
                        actual.assigned_object_id == interfaces[0 if dry_run else 1].id
                    )
                    assert actual.address == ip.address
                    assert actual.description == name
            response = nfclient.run_job(
                "netbox", "move_ip", workers="any", kwargs=kwargs
            )
            result = next(iter(response.values()))
            assert not result["failed"], result
            assert result["status"] == "unchanged", result
        finally:
            for ip in ips:
                ip.delete()
            for port in interfaces:
                port.delete()


@pytest.mark.netbox_worker
def test_resolve_ip_role_without_interface_name() -> None:
    assert resolve_ip_role("192.0.2.1/24", None, []) is None


@pytest.mark.netbox_worker
def test_resolve_ip_role_anycast_without_interface_name() -> None:
    anycast_nets = [ipaddress.ip_network("192.0.2.0/24")]

    assert resolve_ip_role("192.0.2.1/24", None, anycast_nets) == "anycast"


@pytest.mark.netbox_sync_device_prefixes
class TestSyncDevicePrefixes:
    DIFF_KEYS = {"create", "update", "delete", "in_sync"}
    DEVICE = "fn-prefix-sp-1"
    PREFIX_ONLY_INTERFACE = "Loopback251"
    PREFIX_ONLY_IP = "10.85.251.1/32"
    PREFIX_ONLY_PREFIX = "10.85.251.1/32"
    NEW_VRF_INTERFACE = "Loopback252"
    NEW_VRF_PREFIX = "10.85.252.1/32"
    NEW_VRF = "TEST_SYNC_PREFIX_VRF"
    CONTROL_PLANE_INTERFACE = "Ethernet2.101"
    CONTROL_PLANE_PREFIX = "10.185.0.0/31"
    CONTROL_PLANE_VRF = "CONTROL_PLANE"
    WRONG_VRF = "VRF1"
    ANYCAST_PREFIX = "10.85.250.250/32"
    ROUTED_INTERFACE = "Ethernet9"
    ROUTED_PREFIX = "10.85.15.32/30"

    @pytest.fixture(autouse=True)
    def cleanup(self):
        self._cleanup()
        yield
        self._cleanup()

    @classmethod
    def _cleanup(cls):
        nb = get_pynetbox(None)
        for prefix in [
            cls.PREFIX_ONLY_PREFIX,
            cls.NEW_VRF_PREFIX,
            cls.CONTROL_PLANE_PREFIX,
            cls.ANYCAST_PREFIX,
            cls.ROUTED_PREFIX,
        ]:
            for record in list(nb.ipam.prefixes.filter(prefix=prefix)):
                record.delete()
        for record in list(nb.ipam.ip_addresses.filter(address=cls.PREFIX_ONLY_IP)):
            record.delete()
        interface = nb.dcim.interfaces.get(
            device=cls.DEVICE,
            name=cls.PREFIX_ONLY_INTERFACE,
        )
        if interface:
            interface.delete()
        vrf = nb.ipam.vrfs.get(name=cls.NEW_VRF)
        if vrf:
            vrf.delete()

    @staticmethod
    def _sync(nfclient, devices, **kwargs):
        return nfclient.run_job(
            "netbox",
            "sync_device_prefixes",
            workers="any",
            kwargs={"devices": devices, **kwargs},
        )

    def test_create_without_netbox_interface_or_ip(self, nfclient):
        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.PREFIX_ONLY_INTERFACE,
        )
        pprint.pprint(ret)

        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE] == {
                "created": [self.PREFIX_ONLY_PREFIX],
                "updated": [],
                "deleted": [],
                "in_sync": [],
            }
            assert set(result["diff"][self.DEVICE]) == self.DIFF_KEYS
            assert result["diff"][self.DEVICE]["create"] == [self.PREFIX_ONLY_PREFIX]
            assert result["diff"][self.DEVICE]["delete"] == []

        nb = get_pynetbox(nfclient)
        assert nb.ipam.prefixes.get(prefix=self.PREFIX_ONLY_PREFIX) is not None
        assert (
            nb.dcim.interfaces.get(
                device=self.DEVICE,
                name=self.PREFIX_ONLY_INTERFACE,
            )
            is None
        )
        assert not list(nb.ipam.ip_addresses.filter(address=self.PREFIX_ONLY_IP))

    def test_dry_run_does_not_create_prefix(self, nfclient):
        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.PREFIX_ONLY_INTERFACE,
            dry_run=True,
        )
        pprint.pprint(ret)

        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE]["created"] == [self.PREFIX_ONLY_PREFIX]
            assert set(result["diff"][self.DEVICE]) == self.DIFF_KEYS
            assert result["diff"][self.DEVICE]["create"] == [self.PREFIX_ONLY_PREFIX]
        assert (
            get_pynetbox(nfclient).ipam.prefixes.get(prefix=self.PREFIX_ONLY_PREFIX)
            is None
        )

    def test_filter_by_prefix_requires_prefix_containment(self, nfclient):
        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.ROUTED_INTERFACE,
            filter_by_prefix="10.85.15.33/32",
            dry_run=True,
        )
        pprint.pprint(ret)

        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE] == {
                "created": [],
                "updated": [],
                "deleted": [],
                "in_sync": [],
            }
            assert result["diff"][self.DEVICE] == {
                "create": [],
                "update": {},
                "delete": [],
                "in_sync": [],
            }

    def test_ignore_ranges_requires_prefix_containment(self, nfclient):
        included = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.ROUTED_INTERFACE,
            ignore_ranges="10.85.15.33/32",
            dry_run=True,
        )
        excluded = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.ROUTED_INTERFACE,
            ignore_ranges=self.ROUTED_PREFIX,
            dry_run=True,
        )

        for worker, result in included.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE]["created"] == [self.ROUTED_PREFIX]
        for worker, result in excluded.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE] == {
                "created": [],
                "updated": [],
                "deleted": [],
                "in_sync": [],
            }

    def test_second_run_reports_prefix_in_sync(self, nfclient):
        first = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.PREFIX_ONLY_INTERFACE,
        )
        for worker, result in first.items():
            assert not result["failed"], f"{worker} setup failed - {result}"

        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.PREFIX_ONLY_INTERFACE,
        )
        pprint.pprint(ret)
        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE]["created"] == []
            assert result["result"][self.DEVICE]["updated"] == []
            assert result["result"][self.DEVICE]["deleted"] == []
            assert result["result"][self.DEVICE]["in_sync"] == [self.PREFIX_ONLY_PREFIX]
            assert result["diff"][self.DEVICE] == {
                "create": [],
                "update": {},
                "delete": [],
                "in_sync": [self.PREFIX_ONLY_PREFIX],
            }

        nb = get_pynetbox(nfclient)
        nb.ipam.prefixes.get(prefix=self.PREFIX_ONLY_PREFIX).delete()
        nb.ipam.prefixes.create(prefix=self.ANYCAST_PREFIX)
        checks = nfclient.run_job(
            "netbox",
            "check_device_sync",
            workers="any",
            kwargs={
                "devices": [self.DEVICE, "fn-prefix-sp-2"],
                "check_inventory": False,
                "check_interfaces": False,
                "check_vrfs": False,
                "check_vlans": False,
                "check_ip_addresses": False,
                "check_vrrp": False,
                "check_bgp_asns": False,
                "check_bgp_peerings": False,
                "check_bgp_communities": False,
                "sync_kwargs": {
                    "sync_device_prefixes": {
                        "filter_by_name": "Loopback25[01]",
                        "filter_by_prefix": "10.85.250.0/23",
                    }
                },
            },
        )
        for result in checks.values():
            assert not result["failed"], result
            assert result["result"][self.DEVICE]["prefixes"] is False
            assert result["result"][self.DEVICE]["in_sync"] is False
            assert result["result"]["fn-prefix-sp-2"]["prefixes"] is True
            assert result["result"]["fn-prefix-sp-2"]["in_sync"] is True
            assert result["diff"]["prefixes"][self.DEVICE]["create"] == [
                self.PREFIX_ONLY_PREFIX
            ]
            assert result["diff"]["prefixes"]["fn-prefix-sp-2"]["create"] == []

    def test_ignore_vrf_reuses_prefix_in_other_vrf(self, nfclient):
        nb = get_pynetbox(nfclient)
        wrong_vrf = nb.ipam.vrfs.get(name=self.WRONG_VRF)
        existing = nb.ipam.prefixes.create(
            prefix=self.CONTROL_PLANE_PREFIX,
            vrf=wrong_vrf.id,
        )

        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.CONTROL_PLANE_INTERFACE,
        )
        pprint.pprint(ret)
        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE]["in_sync"] == [
                self.CONTROL_PLANE_PREFIX
            ]

        prefixes = list(nb.ipam.prefixes.filter(prefix=self.CONTROL_PLANE_PREFIX))
        assert len(prefixes) == 1
        assert prefixes[0].id == existing.id
        assert prefixes[0].vrf.name == self.WRONG_VRF

    def test_vrf_aware_creates_prefix_in_live_vrf(self, nfclient):
        nb = get_pynetbox(nfclient)
        wrong_vrf = nb.ipam.vrfs.get(name=self.WRONG_VRF)
        wrong_prefix = nb.ipam.prefixes.create(
            prefix=self.CONTROL_PLANE_PREFIX,
            vrf=wrong_vrf.id,
        )

        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.CONTROL_PLANE_INTERFACE,
            ignore_vrf=False,
        )
        pprint.pprint(ret)
        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE]["created"] == [
                self.CONTROL_PLANE_PREFIX
            ]

        prefixes = list(nb.ipam.prefixes.filter(prefix=self.CONTROL_PLANE_PREFIX))
        by_vrf = {
            prefix.vrf.name if prefix.vrf else None: prefix for prefix in prefixes
        }
        assert set(by_vrf) == {self.WRONG_VRF, self.CONTROL_PLANE_VRF}
        assert by_vrf[self.WRONG_VRF].id == wrong_prefix.id

    @pytest.mark.parametrize("dry_run", [False, True])
    def test_vrf_aware_requires_existing_live_vrf(self, nfclient, dry_run):
        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.NEW_VRF_INTERFACE,
            ignore_vrf=False,
            dry_run=dry_run,
        )
        assert ret
        for result in ret.values():
            assert result["resources_failed"] == [self.DEVICE]
            assert any(self.NEW_VRF in error for error in result["errors"])
            assert result["diff"][self.DEVICE]["create"] == [self.NEW_VRF_PREFIX]
            if not dry_run:
                assert result["result"][self.DEVICE]["created"] == []

        nb = get_pynetbox(nfclient)
        assert nb.ipam.vrfs.get(name=self.NEW_VRF) is None
        assert nb.ipam.prefixes.get(prefix=self.NEW_VRF_PREFIX) is None

    def test_ignore_site_false_updates_prefix_to_device_site(self, nfclient):
        nb = get_pynetbox(nfclient)
        nb.ipam.prefixes.create(prefix=self.PREFIX_ONLY_PREFIX)

        ret = self._sync(
            nfclient,
            [self.DEVICE],
            filter_by_name=self.PREFIX_ONLY_INTERFACE,
            ignore_site=False,
        )
        pprint.pprint(ret)
        for worker, result in ret.items():
            assert not result["failed"], f"{worker} failed - {result}"
            assert result["result"][self.DEVICE]["updated"] == [self.PREFIX_ONLY_PREFIX]
            assert self.PREFIX_ONLY_PREFIX in result["diff"][self.DEVICE]["update"]

        prefix = nb.ipam.prefixes.get(prefix=self.PREFIX_ONLY_PREFIX)
        assert prefix.scope.name == nb.dcim.devices.get(name=self.DEVICE).site.name

    def test_shared_prefix_uses_alphabetically_first_device_site(self, nfclient):
        nb = get_pynetbox(nfclient)
        first = nb.dcim.devices.get(name="fn-prefix-sp-1")
        second = nb.dcim.devices.get(name="fn-prefix-sp-2")
        first_original_site = first.site.id if first.site else None
        second_original_placement = {
            "site": second.site.id if second.site else None,
            "rack": second.rack.id if second.rack else None,
            "position": second.position,
            "face": second.face.value if second.face else None,
        }
        first_site = nb.dcim.sites.get(name="NORFAB-LAB")
        second_site = nb.dcim.sites.get(name="SALTNORNIR-LAB")
        assert first_site is not None and second_site is not None

        try:
            first.update({"site": first_site.id})
            second.update(
                {
                    "site": second_site.id,
                    "rack": None,
                    "position": None,
                    "face": None,
                }
            )
            ret = self._sync(
                nfclient,
                ["fn-prefix-sp-2", "fn-prefix-sp-1"],
                filter_by_prefix=self.ANYCAST_PREFIX,
                ignore_site=False,
            )
            pprint.pprint(ret)
            for worker, result in ret.items():
                assert not result["failed"], f"{worker} failed - {result}"
                assert result["result"]["fn-prefix-sp-1"]["created"] == [
                    self.ANYCAST_PREFIX
                ]
                assert result["result"]["fn-prefix-sp-2"]["created"] == []
                for device in ("fn-prefix-sp-1", "fn-prefix-sp-2"):
                    assert result["diff"][device]["create"] == [self.ANYCAST_PREFIX]

            for devices in (
                ["fn-prefix-sp-1", "fn-prefix-sp-2"],
                ["fn-prefix-sp-2", "fn-prefix-sp-1"],
            ):
                repeated = self._sync(
                    nfclient,
                    devices,
                    filter_by_prefix=self.ANYCAST_PREFIX,
                    ignore_site=False,
                )
                for result in repeated.values():
                    assert not result["failed"], result
                    assert result["diff"]["fn-prefix-sp-1"]["in_sync"] == [
                        self.ANYCAST_PREFIX
                    ]
                    assert result["diff"]["fn-prefix-sp-2"]["update"] == {
                        self.ANYCAST_PREFIX: {
                            "site": {
                                "old_value": first_site.id,
                                "new_value": second_site.id,
                            }
                        }
                    }
                    assert result["result"]["fn-prefix-sp-2"]["updated"] == []

            prefix = nb.ipam.prefixes.get(prefix=self.ANYCAST_PREFIX)
            assert prefix.scope.name == first_site.name
            assert len(list(nb.ipam.prefixes.filter(prefix=self.ANYCAST_PREFIX))) == 1
        finally:
            first.update({"site": first_original_site})
            second.update(second_original_placement)

    def test_sync_device_prefixes_with_branch(self, nfclient):
        branch = "sync_device_prefixes_branch_1"
        delete_branch(branch, nfclient)
        try:
            ret = self._sync(
                nfclient,
                [self.DEVICE],
                filter_by_name=self.PREFIX_ONLY_INTERFACE,
                branch=branch,
            )
            pprint.pprint(ret)
            for worker, result in ret.items():
                assert not result["failed"], f"{worker} failed - {result}"
                assert result["result"][self.DEVICE]["created"] == [
                    self.PREFIX_ONLY_PREFIX
                ]

            assert (
                get_pynetbox(nfclient).ipam.prefixes.get(prefix=self.PREFIX_ONLY_PREFIX)
                is None
            )
        finally:
            delete_branch(branch, nfclient)


@pytest.mark.netbox_sync_device_ip
class TestSyncDeviceIP:
    SPINE_DEVICES = ["fn-ipam-sp-1", "fn-ipam-sp-2"]
    FAKENOS_SPINE1 = "fn-ipam-sp-1"
    FAKENOS_DEVICES = ["fn-ipam-sp-1", "fn-ipam-sp-2"]
    JUNOS_DEVICES = ["fn-ipam-junos-1", "fn-ipam-junos-2"]
    ALL_DEVICES = [
        "fn-ipam-sp-1",
        "fn-ipam-sp-2",
        "fn-ipam-lf-1",
        "fn-ipam-lf-2",
        "fn-ipam-lf-3",
    ]
    RESULT_KEYS = {"created", "updated", "in_sync"}
    DIFF_KEYS = {"create", "update", "delete", "in_sync"}

    # Known TEST_SYNC IPs from interfaces_parse_data.json (10.83.x.x / 2001:83ef:: only)
    SPINE1_IP = "10.83.15.33/30"  # fn-ipam-sp-1 Ethernet9 (TEST_SYNC_ROUTED_WITH_MAC)
    SPINE1_INTF = "Ethernet9"
    SPINE1_LOOPBACK_IP = (
        "10.83.4.1/32"  # fn-ipam-sp-1 Loopback10 (TEST_SYNC_LOOPBACK_IPV4)
    )
    SPINE2_IP = "10.83.16.41/30"  # fn-ipam-sp-2 Ethernet9 (TEST_SYNC_ROUTED_WITH_MAC)
    ANYCAST_IP = (
        "10.83.250.250/32"  # Loopback250 on all devices (TEST_SYNC_ANYCAST_IPV4)
    )
    ANYCAST_RANGE = "10.83.250.0/24"
    CONTROL_PLANE_INTF = "Ethernet2.101"
    CONTROL_PLANE_IP = "10.184.0.0/31"
    CONTROL_PLANE_PREFIX = "10.184.0.0/31"
    CONTROL_PLANE_VRF = "CONTROL_PLANE"
    WRONG_VRF = "VRF1"
    JUNOS_VRRP_INTERFACE = "ge-0/0/46.0"
    JUNOS_VRRP_IP = "198.51.183.1/24"

    # ------------------------------------------------------------------ #
    # Class-level helpers                                                  #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _cleanup(nfclient, devices):
        """Delete IPs in 10.83.0.0/16 and 2001:83ef::/32"""
        delete_test_sync_ips(nfclient, devices)

    @staticmethod
    def _sync(nfclient, devices, **extra_kwargs):
        """Run sync_device_ip and return the result dict."""
        return nfclient.run_job(
            "netbox",
            "sync_device_ip",
            workers="any",
            kwargs={"devices": devices, **extra_kwargs},
        )

    @staticmethod
    def _get_nb_ip(nfclient, device, interface):
        """Return a list of NetBox IP address records for the given device interface."""
        pynb = get_pynetbox(nfclient)
        return list(pynb.ipam.ip_addresses.filter(device=device, interface=interface))

    @staticmethod
    def _delete_ip_addresses(nfclient, *addresses):
        """Delete exact IP address records from NetBox."""
        pynb = get_pynetbox(nfclient)
        for address in addresses:
            for ip in list(pynb.ipam.ip_addresses.filter(address=address)):
                ip.delete()

    @staticmethod
    def _delete_exact_prefixes(nfclient, *prefixes):
        """Delete exact prefix records from NetBox."""
        pynb = get_pynetbox(nfclient)
        for prefix in prefixes:
            for pfx in list(pynb.ipam.prefixes.filter(prefix=prefix)):
                pfx.delete()

    @pytest.fixture(autouse=True, scope="class")
    def ensure_test_sync_interfaces(self, nfclient):
        """Create TEST_SYNC interfaces in NetBox for all devices before any IP sync
        test runs. TestSyncDeviceInterfaces cleans these up at the end of its own
        tests, so they must be re-created here."""
        nfclient.run_job(
            "netbox",
            "sync_device_interfaces",
            workers="any",
            kwargs={
                "devices": self.ALL_DEVICES + self.FAKENOS_DEVICES + self.JUNOS_DEVICES
            },
        )
        yield
        delete_interfaces_with_description(
            nfclient,
            self.ALL_DEVICES + self.FAKENOS_DEVICES + self.JUNOS_DEVICES,
            "TEST_SYNC",
        )

    # ------------------------------------------------------------------ #
    # Basic smoke tests                                                    #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_model_accepts_interface_mapping(self):
        inline = SyncDeviceIpInput.model_validate(
            {
                "interface-map": [
                    {
                        "device-name": "fn-ipam-sp-*",
                        "device-type": "Arista *",
                        "match": "Loopback",
                        "replace": "NetBoxLoopback",
                    }
                ]
            }
        )
        assert inline.interface_map[0].replace == "NetBoxLoopback"

        from_url = SyncDeviceIpInput.model_validate(
            {"interface-map": "nf://netbox/interface_map.yaml"}
        )
        assert from_url.interface_map == "nf://netbox/interface_map.yaml"

    def test_sync_device_ip(self, nfclient):
        """Clean IPs from both spines then sync. Both spine IPs must be created;
        result must carry the correct RESULT_KEYS per device."""
        self._cleanup(nfclient, self.SPINE_DEVICES)

        ret = self._sync(nfclient, self.SPINE_DEVICES, batch_size=1)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.SPINE_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no result for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.RESULT_KEYS <= device_data.keys()
                ), f"{worker}:{device} missing keys in result, got: {set(device_data)}"
                assert device_data[
                    "created"
                ], f"{worker}:{device} no IPs created after cleanup"
                assert set(res["diff"][device]) == self.DIFF_KEYS
                assert res["diff"][device]["create"]
                assert res["diff"][device]["delete"] == []

        # Validate both spine IPs exist in NetBox assigned to the correct interface
        pynb = get_pynetbox(nfclient)
        nb_spine1 = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert nb_spine1, f"{self.SPINE1_IP} not found in NetBox for fn-ipam-sp-1"
        assert (
            nb_spine1[0].assigned_object is not None
        ), f"{self.SPINE1_IP} not assigned to any interface on fn-ipam-sp-1"
        assert (
            nb_spine1[0].assigned_object.name == self.SPINE1_INTF
        ), f"{self.SPINE1_IP} assigned to {nb_spine1[0].assigned_object.name!r}, expected {self.SPINE1_INTF!r}"
        nb_spine2 = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE2_IP, device="fn-ipam-sp-2")
        )
        assert nb_spine2, f"{self.SPINE2_IP} not found in NetBox for fn-ipam-sp-2"
        assert (
            nb_spine2[0].assigned_object is not None
        ), f"{self.SPINE2_IP} not assigned to any interface on fn-ipam-sp-2"

    def test_sync_device_ip_dry_run(self, nfclient):
        """Clean IPs from both spines then dry_run. Result keys must be RESULT_KEYS
        and 'created' must be non-empty (no actual NB writes)."""
        self._cleanup(nfclient, self.SPINE_DEVICES)

        ret = self._sync(nfclient, self.SPINE_DEVICES, dry_run=True)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.SPINE_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no result for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.RESULT_KEYS <= device_data.keys()
                ), f"{worker}:{device} dry-run result missing keys, got: {set(device_data)}"
                assert device_data[
                    "created"
                ], f"{worker}:{device} dry-run created list is empty after cleanup"
                assert set(res["diff"][device]) == self.DIFF_KEYS
                assert res["diff"][device]["create"]

        # Verify dry-run made no writes - IPs must still be absent from NetBox
        pynb = get_pynetbox(nfclient)
        ips_in_nb = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert (
            not ips_in_nb
        ), f"dry-run wrote IP {self.SPINE1_IP} to NetBox: {[str(i) for i in ips_in_nb]}"

    def test_sync_device_ip_already_in_sync(self, nfclient):
        """Sync spines, then sync again. The second run must report all IPs as
        in_sync with nothing created."""
        self._cleanup(nfclient, self.SPINE_DEVICES)

        # First sync: create IPs
        setup = self._sync(nfclient, self.SPINE_DEVICES)
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"
            assert res["result"]["fn-ipam-sp-1"][
                "created"
            ], f"{worker} no IPs created during setup sync"

        # Second sync: everything must be in_sync
        ret = self._sync(nfclient, self.SPINE_DEVICES)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device, device_data in res["result"].items():
                assert not device_data[
                    "created"
                ], f"{worker}:{device} unexpected creates on second sync: {device_data['created']}"
                assert device_data[
                    "in_sync"
                ], f"{worker}:{device} in_sync list empty on second sync"
                assert res["diff"][device]["create"] == []
                assert res["diff"][device]["update"] == {}
                assert res["diff"][device]["delete"] == []
                assert set(res["diff"][device]["in_sync"]) == set(
                    device_data["in_sync"]
                )

        # Validate IPs are still correctly assigned in NetBox after second sync
        pynb = get_pynetbox(nfclient)
        nb_ips = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert nb_ips, f"{self.SPINE1_IP} missing from NetBox after second sync"
        assert (
            nb_ips[0].assigned_object is not None
        ), f"{self.SPINE1_IP} lost its interface assignment after second sync"
        assert (
            nb_ips[0].assigned_object.name == self.SPINE1_INTF
        ), f"{self.SPINE1_IP} assigned to wrong interface {nb_ips[0].assigned_object.name!r} after second sync"

    # ------------------------------------------------------------------ #
    # Create scenarios                                                     #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_create(self, nfclient):
        """Clean IPs from spine-1 then sync. Verify Ethernet9 IP is created
        and the NetBox record matches the expected IP value and interface assignment."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_IP} not in created list"

        # Validate the IP record in NetBox
        nb_ips = self._get_nb_ip(nfclient, "fn-ipam-sp-1", self.SPINE1_INTF)
        assert (
            nb_ips
        ), f"{self.SPINE1_IP} not found in NetBox for fn-ipam-sp-1:{self.SPINE1_INTF}"
        ip_values = [str(i) for i in nb_ips]
        assert (
            self.SPINE1_IP in ip_values
        ), f"Expected IP {self.SPINE1_IP} not found in NetBox; got {ip_values}"

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_loopback_role(self, nfclient):
        """Sync spine-1 and verify Loopback10 IP gets the 'loopback' role in NetBox."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            assert (
                self.SPINE1_LOOPBACK_IP in res["result"]["fn-ipam-sp-1"]["created"]
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} not in created list"

        pynb = get_pynetbox(nfclient)
        nb_ip = pynb.ipam.ip_addresses.get(
            address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
        )
        assert nb_ip is not None, f"{self.SPINE1_LOOPBACK_IP} not found in NetBox"
        assert (
            str(nb_ip.role).lower() == "loopback"
        ), f"Expected loopback role for {self.SPINE1_LOOPBACK_IP}, got {nb_ip.role!r}"

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_secondary_role(self, nfclient):
        """Parsed IP roles are created and reconciled in NetBox."""
        device = self.FAKENOS_SPINE1
        interface = "Ethernet2"
        address = "10.83.254.1/24"
        self._delete_ip_addresses(nfclient, address)

        try:
            ret = self._sync(
                nfclient,
                [device],
                filter_by_name=interface,
                filter_by_ip="10.83.254.1",
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                assert address in res["result"][device]["created"]

            pynb = get_pynetbox(nfclient)
            nb_ip = pynb.ipam.ip_addresses.get(
                address=address,
                device=device,
                interface=interface,
            )
            assert nb_ip is not None
            assert str(nb_ip.role).lower() == "secondary"

            nb_ip.update({"role": "loopback"})
            ret = self._sync(
                nfclient,
                [device],
                filter_by_name=interface,
                filter_by_ip="10.83.254.1",
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                assert address in res["result"][device]["updated"]

            nb_ip = pynb.ipam.ip_addresses.get(id=nb_ip.id)
            assert str(nb_ip.role).lower() == "secondary"
        finally:
            self._delete_ip_addresses(nfclient, address)

    def test_sync_device_ip_skips_junos_vrrp_role(self, nfclient):
        """Exclude a parser-labelled VRRP IP from IP synchronization."""
        pynb = get_pynetbox(nfclient)
        self._delete_ip_addresses(nfclient, self.JUNOS_VRRP_IP)

        try:
            parsed = nfclient.run_job(
                "nornir",
                "parse_ttp",
                workers="all",
                kwargs={"get": "interfaces", "FL": self.JUNOS_DEVICES},
            )
            parsed_devices = {}
            for worker, result in parsed.items():
                assert result["failed"] == False, f"{worker} failed - {result}"
                parsed_devices.update(result["result"])
            parsed_vrrp_ips = []
            for device in self.JUNOS_DEVICES:
                interface = next(
                    item
                    for item in parsed_devices[device]
                    if item["name"] == self.JUNOS_VRRP_INTERFACE
                )
                assert {
                    "ip": self.JUNOS_VRRP_IP,
                    "ip_address_role": "vrrp",
                } in interface["ipv4_addresses"]
                parsed_vrrp_ips.extend(
                    (device, address["ip"])
                    for address in interface["ipv4_addresses"]
                    if address["ip_address_role"] == "vrrp"
                )
            assert parsed_vrrp_ips == [
                ("fn-ipam-junos-1", self.JUNOS_VRRP_IP),
                ("fn-ipam-junos-2", self.JUNOS_VRRP_IP),
            ]

            ip_sync = self._sync(
                nfclient,
                self.JUNOS_DEVICES,
                filter_by_ip=self.JUNOS_VRRP_IP.split("/")[0],
            )
            for worker, result in ip_sync.items():
                assert result["failed"] == False, f"{worker} failed - {result}"
                assert result["errors"] == []
                for device in self.JUNOS_DEVICES:
                    assert result["result"][device] == {
                        "created": [],
                        "updated": [],
                        "deleted": [],
                        "in_sync": [],
                    }
                    assert result["diff"][device] == {
                        "create": [],
                        "update": {},
                        "delete": [],
                        "in_sync": [],
                    }
            assert not list(pynb.ipam.ip_addresses.filter(address=self.JUNOS_VRRP_IP))
        finally:
            self._delete_ip_addresses(nfclient, self.JUNOS_VRRP_IP)

    # ------------------------------------------------------------------ #
    # Anycast scenarios                                                    #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_anycast_ranges(self, nfclient):
        """Sync all devices with anycast_ranges set. The anycast IP on Loopback250
        must be created with role='anycast' on each device, creating multiple entries
        for the same IP address (one per device)."""
        self._cleanup(nfclient, self.ALL_DEVICES)

        ret = self._sync(
            nfclient,
            self.ALL_DEVICES,
            anycast_ranges=self.ANYCAST_RANGE,
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.ALL_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no result for {device}"
                assert (
                    self.ANYCAST_IP in res["result"][device]["created"]
                ), f"{worker}:{device} anycast IP {self.ANYCAST_IP} not in created list"

        # Verify multiple entries exist in NetBox (one per device - anycast allows duplicates)
        pynb = get_pynetbox(nfclient)
        nb_anycast_ips = list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
        assert len(nb_anycast_ips) >= len(self.ALL_DEVICES), (
            f"Expected at least {len(self.ALL_DEVICES)} anycast entries for {self.ANYCAST_IP}, "
            f"got {len(nb_anycast_ips)}"
        )
        for ip_entry in nb_anycast_ips:
            assert (
                str(ip_entry.role).lower() == "anycast"
            ), f"Expected anycast role, got {ip_entry.role!r} for {ip_entry}"

        self._cleanup(nfclient, self.ALL_DEVICES)

    @pytest.mark.parametrize(
        ("address", "anycast_range"),
        [
            (ANYCAST_IP, ANYCAST_RANGE),
            ("2001:83ef:250::250/128", "2001:83ef:250::250/128"),
        ],
    )
    def test_sync_device_ip_anycast_reuses_unassigned_once(
        self,
        nfclient: Any,
        request: pytest.FixtureRequest,
        address: str,
        anycast_range: str,
    ) -> None:
        """An unassigned anycast record is reused by only one device per sync."""
        devices = self.SPINE_DEVICES
        self._delete_ip_addresses(nfclient, address)
        request.addfinalizer(lambda: self._delete_ip_addresses(nfclient, address))

        pynb = get_pynetbox(nfclient)
        unassigned_ip = pynb.ipam.ip_addresses.create(address=address)
        sync_kwargs = {
            "anycast_ranges": [anycast_range],
            "filter_by_ip": str(ipaddress.ip_interface(address).ip),
        }

        preview = self._sync(nfclient, devices, dry_run=True, **sync_kwargs)
        assert preview
        for worker, res in preview.items():
            assert not res["failed"], f"{worker} failed - {res}"
            updates = [
                diff["update"][address]
                for diff in res["diff"].values()
                if address in diff["update"]
            ]
            assert len(updates) == 1
            assert updates[0]["role"] == {"old_value": None, "new_value": "anycast"}
            assert updates[0]["assigned_object_id"]["old_value"] is None
            assert updates[0]["assigned_object_id"]["new_value"] is not None
            assert sum(address in diff["create"] for diff in res["diff"].values()) == 1

        ret = self._sync(
            nfclient,
            devices,
            **sync_kwargs,
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            updated = [
                device
                for device in devices
                if address in res["result"][device]["updated"]
            ]
            created = [
                device
                for device in devices
                if address in res["result"][device]["created"]
            ]
            assert len(updated) == 1, f"{worker} expected one reuse, got {updated}"
            assert (
                len(created) == len(devices) - 1
            ), f"{worker} expected {len(devices) - 1} create(s), got {created}"

        nb_anycast_ips = list(pynb.ipam.ip_addresses.filter(address=address))
        assert len(nb_anycast_ips) == len(devices)
        assert unassigned_ip.id in {ip.id for ip in nb_anycast_ips}
        assert len({ip.id for ip in nb_anycast_ips}) == len(devices)
        assert {ip.assigned_object.device.name for ip in nb_anycast_ips} == set(devices)
        assert all(str(ip.role).lower() == "anycast" for ip in nb_anycast_ips)

        rerun = self._sync(nfclient, devices, **sync_kwargs)
        assert rerun
        for worker, res in rerun.items():
            assert not res["failed"], f"{worker} failed - {res}"
            for device in devices:
                actions = res["result"][device]
                assert not actions["created"] and not actions["updated"]
                assert address in actions["in_sync"]

    def test_sync_device_ip_vip_reuses_unassigned_once(self, nfclient):
        """Reuse one NetBox VIP and create another for the second interface."""
        devices = self.SPINE_DEVICES
        pynb = get_pynetbox(nfclient)
        assert not list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
        created_ids = []

        try:
            unassigned = pynb.ipam.ip_addresses.create(
                address=self.ANYCAST_IP, role="vip"
            )
            created_ids.append(unassigned.id)

            ret = self._sync(nfclient, devices, filter_by_ip="10.83.250.250")
            for worker, res in ret.items():
                assert not res["failed"], f"{worker}: {res}"
                assert not res["errors"], f"{worker}: {res['errors']}"
                assert (
                    sum(
                        self.ANYCAST_IP in res["result"][device]["updated"]
                        for device in devices
                    )
                    == 1
                )
                assert (
                    sum(
                        self.ANYCAST_IP in res["result"][device]["created"]
                        for device in devices
                    )
                    == 1
                )

            records = list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
            created_ids.extend(ip.id for ip in records if ip.id != unassigned.id)
            assert len(records) == 2
            assert {ip.assigned_object.device.name for ip in records} == set(devices)
            assert all(str(ip.role).lower() == "vip" for ip in records)

            ret = self._sync(nfclient, devices, filter_by_ip="10.83.250.250")
            for worker, res in ret.items():
                assert not res["failed"], f"{worker}: {res}"
                assert all(
                    self.ANYCAST_IP in res["result"][device]["in_sync"]
                    for device in devices
                )
            assert (
                len(list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))) == 2
            )
        finally:
            for ip in list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP)):
                if ip.id not in created_ids:
                    created_ids.append(ip.id)
            for ip_id in created_ids:
                ip = pynb.ipam.ip_addresses.get(ip_id)
                if ip:
                    ip.delete()

    def test_sync_device_ip_vip_inherits_assigned_netbox_role(self, nfclient):
        """A VIP already assigned elsewhere makes the next assignment a VIP."""
        first_device, second_device = self.SPINE_DEVICES
        pynb = get_pynetbox(nfclient)
        assert not list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
        first_interface = pynb.dcim.interfaces.get(
            device=first_device, name="Loopback250"
        )
        created_ids = []

        try:
            first_ip = pynb.ipam.ip_addresses.create(
                address=self.ANYCAST_IP,
                role="vip",
                assigned_object_type="dcim.interface",
                assigned_object_id=first_interface.id,
            )
            created_ids.append(first_ip.id)

            ret = self._sync(nfclient, [second_device], filter_by_ip="10.83.250.250")
            for worker, res in ret.items():
                assert not res["failed"], f"{worker}: {res}"
                assert not res["errors"], f"{worker}: {res['errors']}"
                assert self.ANYCAST_IP in res["result"][second_device]["created"]

            records = list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
            created_ids.extend(ip.id for ip in records if ip.id != first_ip.id)
            assert len(records) == 2
            assert {ip.assigned_object.device.name for ip in records} == set(
                self.SPINE_DEVICES
            )
            assert all(str(ip.role).lower() == "vip" for ip in records)
        finally:
            for ip in list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP)):
                if ip.id not in created_ids:
                    created_ids.append(ip.id)
            for ip_id in created_ids:
                ip = pynb.ipam.ip_addresses.get(ip_id)
                if ip:
                    ip.delete()

    def test_sync_device_ip_anycast_ranges_nf_url(self, nfclient):
        """Sync anycast IPs using anycast_ranges from an nf:// YAML file."""
        self._cleanup(nfclient, self.ALL_DEVICES)

        ret = self._sync(
            nfclient,
            self.ALL_DEVICES,
            anycast_ranges="nf://netbox/anycast_ranges.yaml",
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.ALL_DEVICES:
                assert (
                    self.ANYCAST_IP in res["result"][device]["created"]
                ), f"{worker}:{device} anycast IP {self.ANYCAST_IP} not in created list"

        pynb = get_pynetbox(nfclient)
        nb_anycast_ips = list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
        assert len(nb_anycast_ips) >= len(self.ALL_DEVICES)
        for ip_entry in nb_anycast_ips:
            assert str(ip_entry.role).lower() == "anycast"

        self._cleanup(nfclient, self.ALL_DEVICES)

    def test_sync_device_ip_anycast_already_in_sync(self, nfclient):
        """Sync all devices with anycast_ranges twice. The second run must report
        anycast IPs as in_sync without creating duplicates."""
        self._cleanup(nfclient, self.ALL_DEVICES)

        # First sync: create anycast IPs
        setup = self._sync(
            nfclient, self.ALL_DEVICES, anycast_ranges=self.ANYCAST_RANGE
        )
        for worker, res in setup.items():
            assert not res["failed"], f"Setup sync failed for {worker}: {res['errors']}"

        # Second sync: anycast IPs must be in_sync
        ret = self._sync(nfclient, self.ALL_DEVICES, anycast_ranges=self.ANYCAST_RANGE)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.ALL_DEVICES:
                device_data = res["result"][device]
                assert (
                    self.ANYCAST_IP in device_data["in_sync"]
                ), f"{worker}:{device} anycast IP {self.ANYCAST_IP} not in in_sync on second run"
                assert (
                    self.ANYCAST_IP not in device_data["created"]
                ), f"{worker}:{device} anycast IP {self.ANYCAST_IP} incorrectly re-created"

        # Validate no extra anycast entries were added by the second sync
        pynb = get_pynetbox(nfclient)
        nb_anycast_ips = list(pynb.ipam.ip_addresses.filter(address=self.ANYCAST_IP))
        assert len(nb_anycast_ips) == len(self.ALL_DEVICES), (
            f"Expected exactly {len(self.ALL_DEVICES)} anycast entries after second sync, "
            f"got {len(nb_anycast_ips)}"
        )

        self._cleanup(nfclient, self.ALL_DEVICES)

    def test_sync_device_ip_anycast_same_interface_ignores_vrf_for_matching(
        self, nfclient
    ):
        """An existing interface assignment takes priority over VRF filtering."""
        device = "fn-ipam-sp-1"
        interface = "Loopback250"
        self._cleanup(nfclient, [device])

        pynb = get_pynetbox(nfclient)
        nb_interface = pynb.dcim.interfaces.get(device=device, name=interface)
        wrong_vrf = pynb.ipam.vrfs.get(name=self.WRONG_VRF)
        existing_ip = pynb.ipam.ip_addresses.create(
            address=self.ANYCAST_IP,
            role="anycast",
            vrf=wrong_vrf.id,
            assigned_object_type="dcim.interface",
            assigned_object_id=nb_interface.id,
        )

        ret = self._sync(
            nfclient,
            [device],
            anycast_ranges=self.ANYCAST_RANGE,
            ignore_vrf=False,
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"][device]
            assert self.ANYCAST_IP in device_data["updated"]
            assert self.ANYCAST_IP not in device_data["created"]

        interface_ips = self._get_nb_ip(nfclient, device, interface)
        matching_ips = [ip for ip in interface_ips if str(ip) == self.ANYCAST_IP]
        assert len(matching_ips) == 1
        assert matching_ips[0].id == existing_ip.id
        assert matching_ips[0].vrf is None

        self._cleanup(nfclient, [device])

    # ------------------------------------------------------------------ #
    # Update scenarios                                                     #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_update_unassigned(self, nfclient):
        """Pre-create spine-1's Ethernet9 IP in NetBox without assigning it to any
        interface, then sync. The IP must be updated (assigned to Ethernet9) rather
        than created."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        # Pre-create IP unassigned
        pynb = get_pynetbox(nfclient)
        pynb.ipam.ip_addresses.create(address=self.SPINE1_IP)

        ret = self._sync(nfclient, ["fn-ipam-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_IP in device_data["updated"]
            ), f"{worker} {self.SPINE1_IP} not in updated list - expected update of unassigned IP"
            assert (
                self.SPINE1_IP not in device_data["created"]
            ), f"{worker} {self.SPINE1_IP} incorrectly listed as created"
            assert self.SPINE1_IP in res["diff"]["fn-ipam-sp-1"]["update"]

        # Validate the IP is now assigned to the correct interface
        nb_ips = self._get_nb_ip(nfclient, "fn-ipam-sp-1", self.SPINE1_INTF)
        assert (
            nb_ips
        ), f"{self.SPINE1_IP} not found on fn-ipam-sp-1:{self.SPINE1_INTF} after update"
        assert any(
            str(i) == self.SPINE1_IP for i in nb_ips
        ), f"{self.SPINE1_IP} value not found on fn-ipam-sp-1:{self.SPINE1_INTF}"

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_update_unassigned_dry_run(self, nfclient):
        """Pre-create spine-1's Ethernet9 IP unassigned in NB. Dry-run sync must
        list it under 'updated', and the IP must remain unassigned after the dry-run."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        pynb = get_pynetbox(nfclient)
        pynb.ipam.ip_addresses.create(address=self.SPINE1_IP)

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], dry_run=True)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_IP in device_data["updated"]
            ), f"{worker} {self.SPINE1_IP} not in updated list for dry-run"
            assert self.SPINE1_IP in res["diff"]["fn-ipam-sp-1"]["update"]

        # Dry-run must not have made any changes - IP must remain unassigned
        pynb = get_pynetbox(nfclient)
        nb_entry = pynb.ipam.ip_addresses.get(address=self.SPINE1_IP)
        assert nb_entry is not None, f"{self.SPINE1_IP} gone from NetBox after dry-run"
        assert (
            nb_entry.assigned_object is None
        ), f"Dry-run unexpectedly assigned {self.SPINE1_IP} to {nb_entry.assigned_object!r}"

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    # ------------------------------------------------------------------ #
    # Duplicate IP scenarios                                               #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_duplicate_assigned_to_other_device(self, nfclient):
        """Pre-assign spine-1's Ethernet9 IP to spine-2's Ethernet9 in NetBox, then
        sync spine-1. The sync must report an error (duplicate non-anycast IP) and
        must NOT create or update the IP for spine-1."""
        self._cleanup(nfclient, self.SPINE_DEVICES)

        # Pre-assign spine-1's IP to spine-2's Ethernet9 (TEST_SYNC interface, cleaned up at end)
        pynb = get_pynetbox(nfclient)
        for ip in pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP):
            if ip.assigned_object is None:
                ip.delete()
        nb_intf = pynb.dcim.interfaces.get(device="fn-ipam-sp-2", name="Ethernet9")
        pynb.ipam.ip_addresses.create(
            address=self.SPINE1_IP,
            assigned_object_type="dcim.interface",
            assigned_object_id=nb_intf.id,
        )

        ret = self._sync(nfclient, ["fn-ipam-sp-1"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert (
                len(res["errors"]) > 0
            ), f"{worker} expected errors for duplicate IP assigned to different device, got none"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_IP not in device_data["created"]
            ), f"{worker} {self.SPINE1_IP} incorrectly created despite conflict"
            assert (
                self.SPINE1_IP not in device_data["updated"]
            ), f"{worker} {self.SPINE1_IP} incorrectly updated despite conflict"

        # Validate the IP is still only on spine-2's Ethernet9, not created for spine-1
        pynb = get_pynetbox(nfclient)
        all_entries = list(pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP))
        assert len(all_entries) == 1, (
            f"Expected exactly 1 entry for {self.SPINE1_IP}, got {len(all_entries)}: "
            f"{[str(i) for i in all_entries]}"
        )
        assert (
            all_entries[0].assigned_object is not None
        ), f"{self.SPINE1_IP} unexpectedly lost its assignment"
        assert all_entries[0].assigned_object.device.name == "fn-ipam-sp-2", (
            f"{self.SPINE1_IP} ended up on wrong device "
            f"{all_entries[0].assigned_object.device.name!r}, expected fn-ipam-sp-2"
        )

        self._cleanup(nfclient, self.SPINE_DEVICES)

    def test_sync_device_ip_duplicate_masks_from_fakenos(self, nfclient):
        """The same FakeNOS host IP with different masks must be rejected."""
        device = "fn-ipam-sp-1"
        addresses = ["10.83.254.1/24", "10.83.254.1/32"]
        pynb = get_pynetbox(nfclient)

        self._delete_ip_addresses(nfclient, *addresses)

        try:
            ret = self._sync(nfclient, [device], filter_by_ip="10.83.254.1")
            pprint.pprint(ret)
            for worker, res in ret.items():
                duplicate_errors = [
                    error
                    for error in res["errors"]
                    if "found duplicate non-anycast IP 10.83.254.1" in error
                ]
                assert (
                    len(duplicate_errors) == 2
                ), f"{worker} did not reject both differently masked IPs: {res}"
                device_data = res["result"][device]
                assert device_data["created"] == []
                assert device_data["updated"] == []

            for address in addresses:
                assert list(pynb.ipam.ip_addresses.filter(address=address)) == []
        finally:
            self._delete_ip_addresses(nfclient, *addresses)

    # ------------------------------------------------------------------ #
    # VRF selection scenarios                                             #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_ignore_vrf_reuses_vrf_scoped_ip(self, nfclient):
        """Default ignore_vrf=True matches by address and leaves VRF unchanged."""
        self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

        pynb = get_pynetbox(nfclient)
        wrong_vrf = pynb.ipam.vrfs.get(name=self.WRONG_VRF)
        assert wrong_vrf is not None, f"VRF {self.WRONG_VRF!r} not found in NetBox"

        try:
            existing_ip = pynb.ipam.ip_addresses.create(
                address=self.CONTROL_PLANE_IP,
                vrf=wrong_vrf.id,
            )
            ret = self._sync(
                nfclient,
                [self.FAKENOS_SPINE1],
                filter_by_name=self.CONTROL_PLANE_INTF,
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                device_data = res["result"][self.FAKENOS_SPINE1]
                assert self.CONTROL_PLANE_IP in device_data["updated"]
                assert self.CONTROL_PLANE_IP not in device_data["created"]

            ips = list(pynb.ipam.ip_addresses.filter(address=self.CONTROL_PLANE_IP))
            assert len(ips) == 1, f"Expected one IP, got {len(ips)}: {ips}"
            assert ips[0].id == existing_ip.id
            assert ips[0].vrf.name == self.WRONG_VRF
            assert ips[0].assigned_object.device.name == self.FAKENOS_SPINE1
            assert ips[0].assigned_object.name == self.CONTROL_PLANE_INTF

        finally:
            self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

    def test_sync_device_ip_vrf_aware_prefers_same_interface(self, nfclient):
        """ignore_vrf=False reuses the IP already assigned to the live interface."""
        self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

        pynb = get_pynetbox(nfclient)
        wrong_vrf = pynb.ipam.vrfs.get(name=self.WRONG_VRF)
        nb_interface = pynb.dcim.interfaces.get(
            device=self.FAKENOS_SPINE1,
            name=self.CONTROL_PLANE_INTF,
        )
        assert wrong_vrf is not None, f"VRF {self.WRONG_VRF!r} not found in NetBox"
        assert nb_interface is not None, (
            f"Interface {self.FAKENOS_SPINE1}:{self.CONTROL_PLANE_INTF} "
            "not found in NetBox"
        )

        try:
            existing_ip = pynb.ipam.ip_addresses.create(
                address=self.CONTROL_PLANE_IP,
                vrf=wrong_vrf.id,
                assigned_object_type="dcim.interface",
                assigned_object_id=nb_interface.id,
            )
            ret = self._sync(
                nfclient,
                [self.FAKENOS_SPINE1],
                filter_by_name=self.CONTROL_PLANE_INTF,
                ignore_vrf=False,
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                device_data = res["result"][self.FAKENOS_SPINE1]
                assert self.CONTROL_PLANE_IP in device_data["updated"]
                assert self.CONTROL_PLANE_IP not in device_data["created"]

            ips = list(pynb.ipam.ip_addresses.filter(address=self.CONTROL_PLANE_IP))
            assert len(ips) == 1, f"Expected one IP, got {len(ips)}: {ips}"
            assert ips[0].id == existing_ip.id
            assert ips[0].vrf.name == self.CONTROL_PLANE_VRF
            assert ips[0].assigned_object.id == nb_interface.id
        finally:
            self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

    def test_sync_device_ip_ignore_vrf_prefers_same_interface(self, nfclient):
        """ignore_vrf=True reuses the interface IP without changing its VRF."""
        self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

        pynb = get_pynetbox(nfclient)
        wrong_vrf = pynb.ipam.vrfs.get(name=self.WRONG_VRF)
        nb_interface = pynb.dcim.interfaces.get(
            device=self.FAKENOS_SPINE1,
            name=self.CONTROL_PLANE_INTF,
        )
        assert wrong_vrf is not None, f"VRF {self.WRONG_VRF!r} not found in NetBox"
        assert nb_interface is not None, (
            f"Interface {self.FAKENOS_SPINE1}:{self.CONTROL_PLANE_INTF} "
            "not found in NetBox"
        )

        try:
            existing_ip = pynb.ipam.ip_addresses.create(
                address=self.CONTROL_PLANE_IP,
                vrf=wrong_vrf.id,
                assigned_object_type="dcim.interface",
                assigned_object_id=nb_interface.id,
            )
            ret = self._sync(
                nfclient,
                [self.FAKENOS_SPINE1],
                filter_by_name=self.CONTROL_PLANE_INTF,
                ignore_vrf=True,
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                device_data = res["result"][self.FAKENOS_SPINE1]
                assert self.CONTROL_PLANE_IP in device_data["in_sync"]
                assert self.CONTROL_PLANE_IP not in device_data["created"]
                assert self.CONTROL_PLANE_IP not in device_data["updated"]

            ips = list(pynb.ipam.ip_addresses.filter(address=self.CONTROL_PLANE_IP))
            assert len(ips) == 1, f"Expected one IP, got {len(ips)}: {ips}"
            assert ips[0].id == existing_ip.id
            assert ips[0].vrf.name == self.WRONG_VRF
            assert ips[0].assigned_object.id == nb_interface.id
        finally:
            self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

    def test_sync_device_ip_vrf_aware_creates_when_matches_are_not_in_vrf(
        self, nfclient
    ):
        """ignore_vrf=False creates an IP in the discovered VRF when needed."""
        self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

        pynb = get_pynetbox(nfclient)
        wrong_vrf = pynb.ipam.vrfs.get(name=self.WRONG_VRF)
        assert wrong_vrf is not None, f"VRF {self.WRONG_VRF!r} not found in NetBox"

        try:
            global_ip = pynb.ipam.ip_addresses.create(address=self.CONTROL_PLANE_IP)
            wrong_vrf_ip = pynb.ipam.ip_addresses.create(
                address=self.CONTROL_PLANE_IP,
                vrf=wrong_vrf.id,
            )
            ret = self._sync(
                nfclient,
                [self.FAKENOS_SPINE1],
                filter_by_name=self.CONTROL_PLANE_INTF,
                ignore_vrf=False,
            )
            pprint.pprint(ret)
            for worker, res in ret.items():
                assert res["failed"] == False, f"{worker} failed - {res}"
                device_data = res["result"][self.FAKENOS_SPINE1]
                assert self.CONTROL_PLANE_IP in device_data["created"]
                assert self.CONTROL_PLANE_IP not in device_data["updated"]

            control_vrf = pynb.ipam.vrfs.get(name=self.CONTROL_PLANE_VRF)
            assert (
                control_vrf is not None
            ), f"Discovered VRF {self.CONTROL_PLANE_VRF!r} was not created"

            ips = list(pynb.ipam.ip_addresses.filter(address=self.CONTROL_PLANE_IP))
            by_vrf = {ip.vrf.name if ip.vrf else None: ip for ip in ips}
            assert set(by_vrf) == {None, self.WRONG_VRF, self.CONTROL_PLANE_VRF}
            assert by_vrf[None].id == global_ip.id
            assert by_vrf[None].assigned_object is None
            assert by_vrf[self.WRONG_VRF].id == wrong_vrf_ip.id
            assert by_vrf[self.WRONG_VRF].assigned_object is None
            assert (
                by_vrf[self.CONTROL_PLANE_VRF].assigned_object.device.name
                == self.FAKENOS_SPINE1
            )
            assert (
                by_vrf[self.CONTROL_PLANE_VRF].assigned_object.name
                == self.CONTROL_PLANE_INTF
            )

        finally:
            self._delete_ip_addresses(nfclient, self.CONTROL_PLANE_IP)

    # ------------------------------------------------------------------ #
    # Edge-case / error scenarios                                          #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_non_existing_device(self, nfclient):
        """Sync against a device name that does not exist in NetBox.
        The task must fail and report an error."""
        ret = self._sync(nfclient, ["nonexistent-device-12345"])
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert (
                len(res["errors"]) > 0
            ), f"{worker} should have errors for nonexistent device"

    def test_sync_device_ip_does_not_create_prefixes(self, nfclient):
        """IP synchronization must not query or create derived prefixes."""
        self._cleanup(nfclient, [self.FAKENOS_SPINE1])
        self._delete_exact_prefixes(nfclient, "10.83.15.32/30")

        ret = self._sync(
            nfclient,
            [self.FAKENOS_SPINE1],
            filter_by_name=self.SPINE1_INTF,
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"

        pynb = get_pynetbox(nfclient)
        assert not list(pynb.ipam.prefixes.filter(prefix="10.83.15.32/30"))
        nb_ips = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_IP,
                device=self.FAKENOS_SPINE1,
            )
        )
        assert nb_ips, f"{self.SPINE1_IP} was not synchronized"

        self._cleanup(nfclient, [self.FAKENOS_SPINE1])
        self._delete_exact_prefixes(nfclient, "10.83.15.32/30")

    # ------------------------------------------------------------------ #
    # Branch scenario                                                      #
    # ------------------------------------------------------------------ #

    def test_sync_device_ip_with_branch(self, nfclient):
        """Clean spine IPs, delete the test branch, then sync into a new branch.
        Result must carry RESULT_KEYS and at least one IP must be created."""
        branch = "sync_device_ip_branch_1"
        delete_branch(branch, nfclient)
        self._cleanup(nfclient, self.SPINE_DEVICES)

        ret = self._sync(nfclient, self.SPINE_DEVICES, branch=branch)
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            for device in self.SPINE_DEVICES:
                assert (
                    device in res["result"]
                ), f"{worker} returned no result for {device}"
            for device, device_data in res["result"].items():
                assert (
                    self.RESULT_KEYS <= device_data.keys()
                ), f"{worker}:{device} missing keys in branch-run result"

        # Validate IPs were NOT written to the main NetBox context (branch-only writes)
        pynb = get_pynetbox(nfclient)
        nb_ips = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert not nb_ips, (
            f"Branch sync wrote {self.SPINE1_IP} to main NetBox context (should be branch-only): "
            f"{[str(i) for i in nb_ips]}"
        )

        delete_branch(branch, nfclient)

    # ------------------------------------------------------------------ #
    # Filter scenarios                                                     #
    # ------------------------------------------------------------------ #

    @pytest.mark.parametrize(
        ("ip_filter", "addresses"),
        [
            (None, ["10.83.4.1/32", "2001:83ef:10:4::1/128"]),
            ("10.83.4.1", ["10.83.4.1/32"]),
        ],
    )
    def test_sync_device_ip_missing_interface(
        self, nfclient: Any, ip_filter: str | None, addresses: list[str]
    ) -> None:
        device = self.FAKENOS_SPINE1
        interface = "MissingLoopback10"
        result = self._sync(
            nfclient,
            [device],
            dry_run=True,
            interface_map=[
                {
                    "device_name": device,
                    "device_type": "*",
                    "match": "Loopback10",
                    "replace": interface,
                }
            ],
            filter_by_name=interface,
            filter_by_ip=ip_filter,
        )
        assert result
        for res in result.values():
            assert not res["failed"], res["errors"]
            assert not res["diff"][device]["create"]
            messages = [
                msg for msg in res["messages"] if msg.startswith("skipping IP ")
            ]
            assert sorted(message.split()[2] for message in messages) == sorted(
                addresses
            )
            for message in messages:
                assert device in message
                assert interface in message
                assert "missing from NetBox" in message
                assert "run interface sync" in message.lower()

    def test_sync_device_ip_interface_map(self, nfclient):
        """Map the live name before filtering and NetBox interface lookup."""
        device = self.FAKENOS_SPINE1
        mapped_name = "NetBoxLoopback10"
        self._cleanup(nfclient, [device])
        pynb = get_pynetbox(nfclient)
        mapped_interface = pynb.dcim.interfaces.get(
            device=device,
            name=mapped_name,
        )
        if mapped_interface:
            mapped_interface.delete()

        interface_map = "nf://netbox/interface_map.yaml"
        try:
            interface_ret = nfclient.run_job(
                "netbox",
                "sync_device_interfaces",
                workers="any",
                kwargs={
                    "devices": [device],
                    "interface_map": interface_map,
                    "filter_by_name": "NetBoxLoopback10",
                },
            )
            for worker, res in interface_ret.items():
                assert res["failed"] is False, f"{worker} failed - {res}"

            ret = self._sync(
                nfclient,
                [device],
                interface_map=interface_map,
                filter_by_name="NetBoxLoopback10",
            )
            for worker, res in ret.items():
                assert res["failed"] is False, f"{worker} failed - {res}"
                assert self.SPINE1_LOOPBACK_IP in res["result"][device]["created"]

            nb_ip = pynb.ipam.ip_addresses.get(
                address=self.SPINE1_LOOPBACK_IP,
                device=device,
            )
            assert nb_ip is not None
            assert nb_ip.assigned_object.name == mapped_name
        finally:
            self._cleanup(nfclient, [device])
            mapped_interface = pynb.dcim.interfaces.get(
                device=device,
                name=mapped_name,
            )
            if mapped_interface:
                mapped_interface.delete()

    def test_sync_device_ip_filter_by_name_loopback(self, nfclient):
        """filter_by_name='Loopback*' must include only loopback interfaces.
        SPINE1_LOOPBACK_IP must be created; SPINE1_IP (Ethernet9) must NOT appear."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_name="Loopback*")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_LOOPBACK_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} not in created with filter_by_name='Loopback*'"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_IP not in all_touched
            ), f"{worker} {self.SPINE1_IP} (Ethernet9) appeared despite filter_by_name='Loopback*'"

        # Validate SPINE1_LOOPBACK_IP written to NetBox; SPINE1_IP absent
        pynb = get_pynetbox(nfclient)
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert (
            nb_loopback
        ), f"{self.SPINE1_LOOPBACK_IP} not found in NetBox after filter_by_name='Loopback*'"
        assert (
            nb_loopback[0].assigned_object is not None
        ), f"{self.SPINE1_LOOPBACK_IP} not assigned to any interface"
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert (
            not nb_eth
        ), f"{self.SPINE1_IP} found in NetBox despite filter_by_name='Loopback*': {[str(i) for i in nb_eth]}"

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_filter_by_name_ethernet(self, nfclient):
        """filter_by_name='Ethernet*' must include only ethernet interfaces.
        SPINE1_IP must be created; SPINE1_LOOPBACK_IP must NOT appear."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_name="Ethernet*")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_IP} not in created with filter_by_name='Ethernet*'"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_LOOPBACK_IP not in all_touched
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} (Loopback10) appeared despite filter_by_name='Ethernet*'"

        # Validate SPINE1_IP written to NetBox assigned to Ethernet9; loopback IP absent
        pynb = get_pynetbox(nfclient)
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert (
            nb_eth
        ), f"{self.SPINE1_IP} not found in NetBox after filter_by_name='Ethernet*'"
        assert (
            nb_eth[0].assigned_object is not None
        ), f"{self.SPINE1_IP} not assigned to any interface"
        assert (
            nb_eth[0].assigned_object.name == self.SPINE1_INTF
        ), f"{self.SPINE1_IP} assigned to {nb_eth[0].assigned_object.name!r}, expected {self.SPINE1_INTF!r}"
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert not nb_loopback, (
            f"{self.SPINE1_LOOPBACK_IP} found in NetBox despite filter_by_name='Ethernet*': "
            f"{[str(i) for i in nb_loopback]}"
        )

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_filter_by_name_no_match(self, nfclient):
        """filter_by_name that matches nothing must result in empty created/updated/in_sync lists."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_name="NonExistent*")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert not device_data[
                "created"
            ], f"{worker} unexpected created IPs with non-matching filter_by_name: {device_data['created']}"
            assert not device_data[
                "updated"
            ], f"{worker} unexpected updated IPs with non-matching filter_by_name: {device_data['updated']}"
            assert res["diff"]["fn-ipam-sp-1"] == {
                "create": [],
                "update": {},
                "delete": [],
                "in_sync": [],
            }

        # Validate no IPs were written to NetBox for spine-1 at all
        pynb = get_pynetbox(nfclient)
        for addr in [self.SPINE1_IP, self.SPINE1_LOOPBACK_IP]:
            nb_ips = list(
                pynb.ipam.ip_addresses.filter(address=addr, device="fn-ipam-sp-1")
            )
            assert (
                not nb_ips
            ), f"{addr} found in NetBox despite non-matching filter_by_name: {[str(i) for i in nb_ips]}"

    def test_sync_device_ip_filter_by_description(self, nfclient):
        """filter_by_description='*LOOPBACK*' must restrict to interfaces whose
        description matches. SPINE1_LOOPBACK_IP must be created; SPINE1_IP must NOT appear.
        """
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_description="*LOOPBACK*")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_LOOPBACK_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} not in created with filter_by_description='*LOOPBACK*'"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_IP not in all_touched
            ), f"{worker} {self.SPINE1_IP} appeared despite filter_by_description='*LOOPBACK*'"

        # Validate SPINE1_LOOPBACK_IP written to NetBox; SPINE1_IP absent
        pynb = get_pynetbox(nfclient)
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert (
            nb_loopback
        ), f"{self.SPINE1_LOOPBACK_IP} not found in NetBox after filter_by_description='*LOOPBACK*'"
        assert (
            nb_loopback[0].assigned_object is not None
        ), f"{self.SPINE1_LOOPBACK_IP} not assigned to any interface"
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert not nb_eth, (
            f"{self.SPINE1_IP} found in NetBox despite filter_by_description='*LOOPBACK*': "
            f"{[str(i) for i in nb_eth]}"
        )

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_filter_by_prefix(self, nfclient):
        """filter_by_prefix='10.83.15.0/24' must include only IPs within that prefix.
        SPINE1_IP (10.83.15.33) must be created; SPINE1_LOOPBACK_IP (10.83.4.1) must NOT appear.
        """
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_prefix="10.83.15.0/24")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_IP} not in created with filter_by_prefix='10.83.15.0/24'"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_LOOPBACK_IP not in all_touched
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} appeared despite filter_by_prefix='10.83.15.0/24'"

        # Validate SPINE1_IP written to NetBox; SPINE1_LOOPBACK_IP absent
        pynb = get_pynetbox(nfclient)
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert (
            nb_eth
        ), f"{self.SPINE1_IP} not found in NetBox after filter_by_prefix='10.83.15.0/24'"
        assert (
            nb_eth[0].assigned_object is not None
        ), f"{self.SPINE1_IP} not assigned to any interface"
        assert (
            nb_eth[0].assigned_object.name == self.SPINE1_INTF
        ), f"{self.SPINE1_IP} assigned to {nb_eth[0].assigned_object.name!r}, expected {self.SPINE1_INTF!r}"
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert not nb_loopback, (
            f"{self.SPINE1_LOOPBACK_IP} found in NetBox despite filter_by_prefix='10.83.15.0/24': "
            f"{[str(i) for i in nb_loopback]}"
        )

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_filter_by_prefix_loopback_range(self, nfclient):
        """filter_by_prefix='10.83.4.0/24' must include only IPs within that prefix.
        SPINE1_LOOPBACK_IP (10.83.4.1) must be created; SPINE1_IP (10.83.15.33) must NOT appear.
        """
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_prefix="10.83.4.0/24")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_LOOPBACK_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} not in created with filter_by_prefix='10.83.4.0/24'"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_IP not in all_touched
            ), f"{worker} {self.SPINE1_IP} appeared despite filter_by_prefix='10.83.4.0/24'"

        # Validate SPINE1_LOOPBACK_IP written to NetBox; SPINE1_IP absent
        pynb = get_pynetbox(nfclient)
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert (
            nb_loopback
        ), f"{self.SPINE1_LOOPBACK_IP} not found in NetBox after filter_by_prefix='10.83.4.0/24'"
        assert (
            nb_loopback[0].assigned_object is not None
        ), f"{self.SPINE1_LOOPBACK_IP} not assigned to any interface"
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert not nb_eth, (
            f"{self.SPINE1_IP} found in NetBox despite filter_by_prefix='10.83.4.0/24': "
            f"{[str(i) for i in nb_eth]}"
        )

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_filter_by_ip(self, nfclient):
        """filter_by_ip='10.83.4.*' glob must include only matching IP host addresses.
        SPINE1_LOOPBACK_IP (10.83.4.1) must be created; SPINE1_IP (10.83.15.33) must NOT appear.
        """
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(nfclient, ["fn-ipam-sp-1"], filter_by_ip="10.83.4.*")
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_LOOPBACK_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} not in created with filter_by_ip='10.83.4.*'"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_IP not in all_touched
            ), f"{worker} {self.SPINE1_IP} appeared despite filter_by_ip='10.83.4.*'"

        # Validate SPINE1_LOOPBACK_IP written to NetBox; SPINE1_IP absent
        pynb = get_pynetbox(nfclient)
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert (
            nb_loopback
        ), f"{self.SPINE1_LOOPBACK_IP} not found in NetBox after filter_by_ip='10.83.4.*'"
        assert (
            nb_loopback[0].assigned_object is not None
        ), f"{self.SPINE1_LOOPBACK_IP} not assigned to any interface"
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert not nb_eth, (
            f"{self.SPINE1_IP} found in NetBox despite filter_by_ip='10.83.4.*': "
            f"{[str(i) for i in nb_eth]}"
        )

        self._cleanup(nfclient, ["fn-ipam-sp-1"])

    def test_sync_device_ip_filter_by_name_and_prefix_combined(self, nfclient):
        """Combining filter_by_name='Loopback*' with filter_by_prefix='10.83.4.0/24' must
        intersect both filters - only SPINE1_LOOPBACK_IP must be created."""
        self._cleanup(nfclient, ["fn-ipam-sp-1"])

        ret = self._sync(
            nfclient,
            ["fn-ipam-sp-1"],
            filter_by_name="Loopback*",
            filter_by_prefix="10.83.4.0/24",
        )
        pprint.pprint(ret)
        for worker, res in ret.items():
            assert res["failed"] == False, f"{worker} failed - {res}"
            device_data = res["result"]["fn-ipam-sp-1"]
            assert (
                self.SPINE1_LOOPBACK_IP in device_data["created"]
            ), f"{worker} {self.SPINE1_LOOPBACK_IP} not in created with combined filters"
            all_touched = (
                device_data["created"] + device_data["updated"] + device_data["in_sync"]
            )
            assert (
                self.SPINE1_IP not in all_touched
            ), f"{worker} {self.SPINE1_IP} appeared despite combined name+prefix filters"
            # ANYCAST_IP is on Loopback250 but outside 10.83.4.0/24 - must not appear
            assert (
                self.ANYCAST_IP not in all_touched
            ), f"{worker} {self.ANYCAST_IP} (Loopback250) appeared despite filter_by_prefix='10.83.4.0/24'"

        # Validate only SPINE1_LOOPBACK_IP written to NetBox; SPINE1_IP and ANYCAST_IP absent
        pynb = get_pynetbox(nfclient)
        nb_loopback = list(
            pynb.ipam.ip_addresses.filter(
                address=self.SPINE1_LOOPBACK_IP, device="fn-ipam-sp-1"
            )
        )
        assert (
            nb_loopback
        ), f"{self.SPINE1_LOOPBACK_IP} not found in NetBox after combined filter_by_name+filter_by_prefix"
        assert (
            nb_loopback[0].assigned_object is not None
        ), f"{self.SPINE1_LOOPBACK_IP} not assigned to any interface"
        nb_eth = list(
            pynb.ipam.ip_addresses.filter(address=self.SPINE1_IP, device="fn-ipam-sp-1")
        )
        assert (
            not nb_eth
        ), f"{self.SPINE1_IP} found in NetBox despite combined filters: {[str(i) for i in nb_eth]}"
        nb_anycast = list(
            pynb.ipam.ip_addresses.filter(
                address=self.ANYCAST_IP, device="fn-ipam-sp-1"
            )
        )
        assert not nb_anycast, (
            f"{self.ANYCAST_IP} found in NetBox despite filter_by_prefix='10.83.4.0/24': "
            f"{[str(i) for i in nb_anycast]}"
        )

        self._cleanup(nfclient, ["fn-ipam-sp-1"])


@pytest.mark.netbox_create_ip
class TestCreateIP:
    @pytest.mark.parametrize("ip_index", [None, 1])
    def test_create_ip_vrf_and_tag_reuse(
        self, nfclient: Any, ip_index: int | None
    ) -> None:
        """Use only an explicit VRF, default to global and merge tags once."""
        nb = get_pynetbox(nfclient)
        if (
            list(nb.ipam.prefixes.filter(within_include="198.19.250.8/30"))
            or list(nb.ipam.ip_addresses.filter(parent="198.19.250.8/30"))
            or nb.dcim.interfaces.get(device="fceos5", name="NORFAB-IP-VRF")
        ):
            pytest.fail("VRF allocation test-owned data already exists")
        prefix = global_prefix = interface = None
        try:
            global_prefix = nb.ipam.prefixes.create(prefix="198.19.250.8/30")
            prefix = nb.ipam.prefixes.create(
                prefix="198.19.250.8/30", vrf=nb.ipam.vrfs.get(name="VRF1").id
            )
            interface = nb.dcim.interfaces.create(
                device=nb.dcim.devices.get(name="fceos5").id,
                name="NORFAB-IP-VRF",
                type="virtual",
                vrf=nb.ipam.vrfs.get(name="VRF1").id,
            )
            nb.ipam.ip_addresses.create(
                address="198.19.250.9/30",
                assigned_object_type="dcim.interface",
                assigned_object_id=interface.id,
            )
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.8/30",
                    "device": "fceos5",
                    "interface": "NORFAB-IP-VRF",
                    "ip_index": ip_index,
                    "vrf": "VRF1",
                    "tags": ["NORFAB"],
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["status"],
                result["result"]["address"],
            ) == (False, "created", "198.19.250.9/30"), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.8/30",
                    "device": "fceos5",
                    "interface": "NORFAB-IP-VRF",
                    "ip_index": ip_index,
                    "vrf": "VRF1",
                    "tags": ["NORFAB", "ACCESS"],
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["status"]) == (False, "updated"), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.8/30",
                    "device": "fceos5",
                    "interface": "NORFAB-IP-VRF",
                    "ip_index": ip_index,
                    "vrf": "VRF1",
                    "tags": ["NORFAB", "ACCESS"],
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["status"]) == (False, "unchanged"), result
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.8/30",
                    "device": "fceos5",
                    "interface": "NORFAB-IP-VRF",
                    "ip_index": ip_index,
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["status"], result["result"]["vrf"]) == (
                False,
                "unchanged",
                "None",
            ), result
            assert sorted(
                (
                    ip.address,
                    ip.vrf.name if ip.vrf else "",
                    sorted(t.name for t in ip.tags),
                )
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.250.8/30")
            ) == [
                ("198.19.250.9/30", "", []),
                ("198.19.250.9/30", "VRF1", ["ACCESS", "NORFAB"]),
            ]
        finally:
            if prefix is not None:
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.250.8/30"):
                    ip.delete()
            if interface is not None:
                interface.delete()
            if prefix is not None:
                prefix.delete()
            if global_prefix is not None:
                global_prefix.delete()

    def test_ip_indexes_on_same_interface(self, nfclient: Any) -> None:
        """Create two indexed IPs and reuse each without changing either role."""
        nb = get_pynetbox(nfclient)
        if (
            nb.ipam.prefixes.get(prefix="198.19.237.0/29")
            or list(nb.ipam.ip_addresses.filter(parent="198.19.237.0/29"))
            or nb.dcim.interfaces.get(device="fceos4", name="NORFAB-IP-INDEX")
        ):
            pytest.fail("indexed interface test-owned records already exist")

        prefix = interface = None
        try:
            prefix = nb.ipam.prefixes.create(prefix="198.19.237.0/29")
            interface = nb.dcim.interfaces.create(
                device=nb.dcim.devices.get(name="fceos4").id,
                name="NORFAB-IP-INDEX",
                type="virtual",
            )
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.237.0/29",
                    "device": "fceos4",
                    "interface": "NORFAB-IP-INDEX",
                    "ip_index": 1,
                    "role": "anycast",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["status"],
                result["result"]["address"],
            ) == (False, "created", "198.19.237.1/29"), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.237.0/29",
                    "device": "fceos4",
                    "interface": "NORFAB-IP-INDEX",
                    "ip_index": 2,
                    "role": "vip",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["status"],
                result["result"]["address"],
            ) == (False, "created", "198.19.237.2/29"), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.237.0/29",
                    "device": "fceos4",
                    "interface": "NORFAB-IP-INDEX",
                    "ip_index": 1,
                    "role": "anycast",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["status"],
                result["result"]["address"],
            ) == (False, "unchanged", "198.19.237.1/29"), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.237.0/29",
                    "device": "fceos4",
                    "interface": "NORFAB-IP-INDEX",
                    "ip_index": 2,
                    "role": "vip",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["status"],
                result["result"]["address"],
            ) == (False, "unchanged", "198.19.237.2/29"), result
            assert sorted(
                (
                    ip.address,
                    ip.role.value,
                    ip.assigned_object.device.name,
                    ip.assigned_object.name,
                )
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.237.0/29")
            ) == [
                ("198.19.237.1/29", "anycast", "fceos4", "NORFAB-IP-INDEX"),
                ("198.19.237.2/29", "vip", "fceos4", "NORFAB-IP-INDEX"),
            ]
        finally:
            if prefix is not None:
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.237.0/29"):
                    ip.delete()
            if interface is not None:
                interface.delete()
            if prefix is not None:
                prefix.delete()

    def test_create_ip_reports_peer_allocation_error(self, nfclient: Any) -> None:
        """Keep the local IP and report an exhausted peer allocation."""
        nb = get_pynetbox(nfclient)
        parent = "198.19.249.8/31"
        if nb.ipam.prefixes.get(prefix=parent) or list(
            nb.ipam.ip_addresses.filter(parent=parent)
        ):
            pytest.skip("peer allocation test prefix already contains data")

        prefix = nb.ipam.prefixes.create(prefix=parent)
        try:
            nb.ipam.ip_addresses.create(address="198.19.249.8/31")
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": parent,
                    "device": "fceos4",
                    "interface": "Port-Channel1.101",
                    "create_peer_ip": True,
                },
            )
            result = next(iter(reply.values()))
            assert not result["failed"]
            assert result["result"]["address"] == "198.19.249.9/31"
            assert "peer" not in result["result"]
            assert result["errors"]
            assert "failed to allocate link peer IP" in result["errors"][0]
            assert (
                "local IP '198.19.249.9/31' may already be allocated"
                in result["errors"][0]
            )
            assert nb.ipam.ip_addresses.get(address="198.19.249.9/31")
        finally:
            for ip in nb.ipam.ip_addresses.filter(parent=parent):
                ip.delete()
            prefix.delete()

    def test_create_ip_sets_and_updates_status(self, nfclient: Any) -> None:
        """Apply the requested status to new and reused IP addresses."""
        nb = get_pynetbox(nfclient)
        parent = "198.19.249.0/29"
        description = "NORFAB IP STATUS TEST"
        if nb.ipam.prefixes.get(prefix=parent) or list(
            nb.ipam.ip_addresses.filter(parent=parent)
        ):
            pytest.skip("IP status test prefix already contains data")

        prefix = nb.ipam.prefixes.create(prefix=parent)
        try:
            addresses = []
            for requested_status in ("reserved", "deprecated"):
                reply = nfclient.run_job(
                    "netbox",
                    "create_ip",
                    workers="any",
                    kwargs={
                        "prefix": parent,
                        "description": description,
                        "status": requested_status,
                        "create_peer_ip": False,
                    },
                )
                result = next(iter(reply.values()))
                assert not result["failed"], result
                addresses.append(result["result"]["address"])
                ip = nb.ipam.ip_addresses.get(address=addresses[-1])
                assert ip.status.value == requested_status
            assert addresses[0] == addresses[1]
        finally:
            for ip in nb.ipam.ip_addresses.filter(parent=parent):
                ip.delete()
            prefix.delete()

    @pytest.mark.parametrize(
        "pool,address,primary_field",
        [
            ("198.19.250.0/30", "198.19.250.1/30", "primary_ip4"),
            ("2001:db8:250:24::/126", "2001:db8:250:24::1/126", "primary_ip6"),
        ],
    )
    def test_promote_existing_interface_ip_to_primary(
        self, nfclient: Any, pool: str, address: str, primary_field: str
    ) -> None:
        """Promote the existing interface IP and restore the device's primary."""
        nb = get_pynetbox(nfclient)
        if list(nb.ipam.prefixes.filter(within_include=pool)) or list(
            nb.ipam.ip_addresses.filter(parent=pool)
        ):
            pytest.fail("primary IP test-owned prefix or addresses already exist")

        device = nb.dcim.devices.get(name="fceos5")
        original_primary = getattr(device, primary_field)
        original_primary = original_primary.id if original_primary else None
        prefix = nb.ipam.prefixes.create(prefix=pool)
        try:
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": pool,
                    "device": "fceos5",
                    "interface": "eth1",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                address,
            ), result
            original_ip = nb.ipam.ip_addresses.get(address=address)

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": pool,
                    "device": "fceos5",
                    "interface": "eth1",
                    "create_peer_ip": False,
                    "is_primary": True,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                address,
            ), result
            assert (
                getattr(nb.dcim.devices.get(name="fceos5"), primary_field).id
                == original_ip.id
            )
            assert [ip.address for ip in nb.ipam.ip_addresses.filter(parent=pool)] == [
                address
            ]
        finally:
            nb.dcim.devices.get(name="fceos5").update({primary_field: original_primary})
            for ip in nb.ipam.ip_addresses.filter(parent=pool):
                ip.delete()
            prefix.delete()

    def test_ip_index_with_child_subnet(self, nfclient: Any) -> None:
        """Reuse the existing child-subnet assignment before considering an index."""
        nb = get_pynetbox(nfclient)
        if list(nb.ipam.prefixes.filter(within_include="198.19.248.16/29")) or list(
            nb.ipam.ip_addresses.filter(parent="198.19.248.16/29")
        ):
            pytest.skip("indexed child test prefix already contains data")
        prefix = nb.ipam.prefixes.create(prefix="198.19.248.16/29")
        other_prefix = None
        try:
            other_prefix = nb.ipam.prefixes.create(
                prefix="198.19.248.16/29", vrf=nb.ipam.vrfs.get(name="VRF1").id
            )
            # An identical child in another VRF must remain untouched.
            nb.ipam.prefixes.create(
                prefix="198.19.248.16/31", vrf=nb.ipam.vrfs.get(name="VRF1").id
            )
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.16/29",
                    "mask_len": 31,
                    "ip_index": 1,
                    "description": "NORFAB INDEXED CHILD SUBNET",
                    "device": "fn-ceos-sp-1",
                    "interface": "Loopback0",
                    "role": "anycast",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.16/31",
            ), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.16/29",
                    "mask_len": 31,
                    "ip_index": 2,
                    "description": "NORFAB INDEXED CHILD SUBNET",
                    "device": "fn-ceos-sp-1",
                    "interface": "Loopback0",
                    "role": "anycast",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.16/31",
            ), result

            assert [
                (ip.address, ip.vrf)
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.16/29")
            ] == [("198.19.248.16/31", None)]
            assert sorted(
                (str(child), child.vrf.name if child.vrf else "")
                for child in nb.ipam.prefixes.filter(within="198.19.248.16/29")
            ) == [("198.19.248.16/31", ""), ("198.19.248.16/31", "VRF1")]
        finally:
            for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.16/29"):
                ip.delete()
            for child in nb.ipam.prefixes.filter(within="198.19.248.16/29"):
                child.delete()
            prefix.delete()
            if other_prefix is not None:
                other_prefix.delete()

    def test_indexed_vip_duplicates_unassigned(self, nfclient: Any) -> None:
        """Keep an unassigned VIP and create a separate interface assignment."""
        nb = get_pynetbox(nfclient)
        if nb.ipam.prefixes.get(prefix="198.19.248.8/31") or list(
            nb.ipam.ip_addresses.filter(parent="198.19.248.8/31")
        ):
            pytest.skip("indexed VIP test prefix already contains data")
        prefix = nb.ipam.prefixes.create(prefix="198.19.248.8/31")
        try:
            original = nb.ipam.ip_addresses.create(address="198.19.248.8/31")
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.8/31",
                    "ip_index": 1,
                    "device": "fn-ceos-sp-1",
                    "interface": "Loopback0",
                    "role": "vip",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.8/31",
            ), result
            assert nb.ipam.ip_addresses.get(id=original.id).assigned_object is None
            assert sorted(
                (
                    ip.address,
                    ip.role.value,
                    ip.assigned_object.device.name if ip.assigned_object else "",
                    ip.assigned_object.name if ip.assigned_object else "",
                )
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.8/31")
            ) == [
                ("198.19.248.8/31", "vip", "", ""),
                ("198.19.248.8/31", "vip", "fn-ceos-sp-1", "Loopback0"),
            ]
        finally:
            for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.8/31"):
                ip.delete()
            prefix.delete()

    def test_ip_index_usable_hosts(self, nfclient: Any) -> None:
        """Preview both usable /30 hosts and reject an out-of-range index."""
        nb = get_pynetbox(nfclient)
        if nb.ipam.prefixes.get(prefix="198.19.248.4/30") or list(
            nb.ipam.ip_addresses.filter(parent="198.19.248.4/30")
        ):
            pytest.skip("indexed IP test prefix already contains data")
        prefix = nb.ipam.prefixes.create(prefix="198.19.248.4/30")
        try:
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={"prefix": "198.19.248.4/30", "ip_index": 1, "dry_run": True},
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.5/30",
            ), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={"prefix": "198.19.248.4/30", "ip_index": 2, "dry_run": True},
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.6/30",
            ), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={"prefix": "198.19.248.4/30", "ip_index": 3, "dry_run": True},
            )
            result = next(iter(reply.values()))
            assert result["failed"] is True, result
            assert list(nb.ipam.ip_addresses.filter(parent="198.19.248.4/30")) == []
        finally:
            prefix.delete()

    @pytest.mark.parametrize("role", ["anycast", "vip"])
    def test_indexed_shared_ip(self, nfclient: Any, role: str) -> None:
        """Share index 1 across devices, add index 2 and preview without writes."""
        nb = get_pynetbox(nfclient)
        if nb.ipam.prefixes.get(prefix="198.19.248.0/31") or list(
            nb.ipam.ip_addresses.filter(parent="198.19.248.0/31")
        ):
            pytest.skip("indexed IP test prefix already contains data")
        prefix = nb.ipam.prefixes.create(prefix="198.19.248.0/31")
        try:
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.0/31",
                    "ip_index": 1,
                    "device": "fn-ceos-sp-1",
                    "interface": "Loopback0",
                    "role": role,
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.0/31",
            ), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.0/31",
                    "ip_index": 1,
                    "device": "fn-ceos-sp-2",
                    "interface": "Loopback0",
                    "role": role,
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.248.0/31",
            ), result

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.0/31",
                    "ip_index": 2,
                    "device": "fn-ceos-sp-2",
                    "interface": "Loopback0",
                    "role": role,
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["status"],
                result["result"]["address"],
            ) == (False, "created", "198.19.248.1/31"), result
            assert sorted(
                (
                    ip.address,
                    ip.role.value,
                    ip.assigned_object.device.name,
                    ip.assigned_object.name,
                )
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.0/31")
            ) == [
                ("198.19.248.0/31", role, "fn-ceos-sp-1", "Loopback0"),
                ("198.19.248.0/31", role, "fn-ceos-sp-2", "Loopback0"),
                ("198.19.248.1/31", role, "fn-ceos-sp-2", "Loopback0"),
            ]

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.248.0/31",
                    "ip_index": 2,
                    "role": "vip",
                    "create_peer_ip": False,
                    "dry_run": True,
                },
            )
            result = next(iter(reply.values()))
            assert (
                result["failed"],
                result["dry_run"],
                result["result"]["address"],
            ) == (False, True, "198.19.248.1/31"), result
            assert sorted(
                (
                    ip.address,
                    ip.role.value,
                    ip.assigned_object.device.name,
                    ip.assigned_object.name,
                )
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.0/31")
            ) == [
                ("198.19.248.0/31", role, "fn-ceos-sp-1", "Loopback0"),
                ("198.19.248.0/31", role, "fn-ceos-sp-2", "Loopback0"),
                ("198.19.248.1/31", role, "fn-ceos-sp-2", "Loopback0"),
            ]
        finally:
            for ip in nb.ipam.ip_addresses.filter(parent="198.19.248.0/31"):
                ip.delete()
            prefix.delete()

    def test_merges_named_custom_field_references(self, nfclient: Any) -> None:
        """Replace a site reference and add to site references on the same IP."""
        nb = get_pynetbox(nfclient)
        if (
            list(nb.ipam.prefixes.filter(within_include="198.19.250.4/30"))
            or list(nb.ipam.ip_addresses.filter(parent="198.19.250.4/30"))
            or nb.extras.custom_fields.get(name="norfab_create_ip_reference_site")
            or nb.extras.custom_fields.get(name="norfab_create_ip_reference_sites")
        ):
            pytest.fail(
                "IP reference test-owned prefix, addresses or fields already exist"
            )

        prefix = None
        fields = []
        try:
            prefix = nb.ipam.prefixes.create(prefix="198.19.250.4/30")
            fields.append(
                nb.extras.custom_fields.create(
                    name="norfab_create_ip_reference_site",
                    type="object",
                    object_types=["ipam.ipaddress"],
                    related_object_type="dcim.site",
                )
            )
            fields.append(
                nb.extras.custom_fields.create(
                    name="norfab_create_ip_reference_sites",
                    type="multiobject",
                    object_types=["ipam.ipaddress"],
                    related_object_type="dcim.site",
                )
            )
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.4/30",
                    "description": "NORFAB IP REFERENCE TEST",
                    "create_peer_ip": False,
                    "custom_fields": {
                        "norfab_create_ip_reference_site": "NORFAB-LAB",
                        "norfab_create_ip_reference_sites": ["NORFAB-LAB"],
                    },
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.250.5/30",
            ), result
            ip = nb.ipam.ip_addresses.get(address="198.19.250.5/30")
            assert (
                ip.custom_fields["norfab_create_ip_reference_site"]["name"],
                [
                    site["name"]
                    for site in ip.custom_fields["norfab_create_ip_reference_sites"]
                ],
            ) == ("NORFAB-LAB", ["NORFAB-LAB"])

            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.4/30",
                    "description": "NORFAB IP REFERENCE TEST",
                    "create_peer_ip": False,
                    "custom_fields": {
                        "norfab_create_ip_reference_site": "SALTNORNIR-LAB",
                        "norfab_create_ip_reference_sites": ["SALTNORNIR-LAB"],
                    },
                },
            )
            result = next(iter(reply.values()))
            assert (result["failed"], result["result"]["address"]) == (
                False,
                "198.19.250.5/30",
            ), result
            ip = nb.ipam.ip_addresses.get(address="198.19.250.5/30")
            assert (
                ip.custom_fields["norfab_create_ip_reference_site"]["name"],
                sorted(
                    site["name"]
                    for site in ip.custom_fields["norfab_create_ip_reference_sites"]
                ),
            ) == ("SALTNORNIR-LAB", ["NORFAB-LAB", "SALTNORNIR-LAB"])
            assert [
                ip.address
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.250.4/30")
            ] == ["198.19.250.5/30"]
        finally:
            if prefix is not None:
                for ip in nb.ipam.ip_addresses.filter(parent="198.19.250.4/30"):
                    ip.delete()
            for field in reversed(fields):
                field.delete()
            if prefix is not None:
                prefix.delete()

    @pytest.mark.parametrize("protocol, mask_len", [("vrrp2", None), ("vrrp3", 32)])
    def test_create_ip_vrrp_group(self, nfclient, protocol, mask_len):
        """Allocate and reuse a group VIP, including previews and lookup failures."""
        nb = get_pynetbox(nfclient)
        parent = "198.19.247.0/24"
        name = "NORFAB CREATE IP VRRP"
        if (
            list(nb.ipam.prefixes.filter(within_include=parent))
            or list(nb.ipam.ip_addresses.filter(parent=parent))
            or nb.ipam.fhrp_groups.get(name=name)
        ):
            pytest.skip("VRRP allocation test data already exists")
        owned = []
        try:
            owned.append(nb.ipam.prefixes.create(prefix=parent))
            group = nb.ipam.fhrp_groups.create(
                name=name, protocol=protocol, group_id=247
            )
            owned.append(group)
            address = None
            for dry_run, index in ((True, 1), (False, 1), (False, 2), (True, 2)):
                reply = nfclient.run_job(
                    "netbox",
                    "create_ip",
                    workers="any",
                    kwargs={
                        "prefix": parent,
                        "vrrp_group": name,
                        "ip_index": index,
                        "description": "NORFAB INDEXED VRRP ADDRESS",
                        "dry_run": dry_run,
                        "mask_len": mask_len,
                    },
                )
                assert reply
                for result in reply.values():
                    assert not result["failed"], result
                    assert result["result"]["vrrp_group"] == name
                    if address is not None:
                        assert result["result"]["address"] == address
                    if not dry_run:
                        address = result["result"]["address"]
                ips = list(nb.ipam.ip_addresses.filter(parent=parent))
                assert len(ips) == (1 if address else 0)
                if ips:
                    assert ips[0].assigned_object_type == "ipam.fhrpgroup"
                    assert ips[0].assigned_object_id == group.id
                    assert ips[0].role.value == "vrrp"
            for options in (
                {"vrrp_group": name + " MISSING"},
                {"vrrp_group": name, "device": "leaf-1"},
                {"vrrp_group": name, "interface": "Vlan100"},
                {"vrrp_group": name, "is_primary": True},
            ):
                reply = nfclient.run_job(
                    "netbox",
                    "create_ip",
                    workers="any",
                    kwargs={"prefix": parent, **options},
                )
                assert reply
                for result in reply.values():
                    assert result["failed"], result
                    assert result["errors"], result
                assert len(list(nb.ipam.ip_addresses.filter(parent=parent))) == 1
        finally:
            if owned:
                for ip in nb.ipam.ip_addresses.filter(parent=parent):
                    ip.delete()
            if owned:
                for child in nb.ipam.prefixes.filter(within=parent):
                    child.delete()
            for record in reversed(owned):
                record.delete()

    @pytest.mark.parametrize(
        "prefix,mask_len",
        [
            ("198.18.253.0/30", 32),
            ("2001:db8:ffff:253::/126", 128),
            ("198.18.253.9/32", None),
            ("2001:db8:ffff:253::9/128", None),
        ],
    )
    def test_host_allocation_default_peer(self, nfclient, prefix, mask_len):
        """Allocate host addresses with default peer settings and reuse on repeat."""
        nb = get_pynetbox(nfclient)
        if list(nb.ipam.prefixes.filter(within_include=prefix)) or list(
            nb.ipam.ip_addresses.filter(parent=prefix)
        ):
            pytest.skip("Host allocation test pool already contains objects")
        parent = nb.ipam.prefixes.create(
            {"prefix": prefix, "description": "NORFAB HOST ALLOCATION TEST"}
        )
        try:
            addresses = []
            for _ in range(2):
                reply = nfclient.run_job(
                    "netbox",
                    "create_ip",
                    workers="any",
                    kwargs={
                        "prefix": prefix,
                        "mask_len": mask_len,
                        "description": "NORFAB HOST ALLOCATION TEST",
                    },
                )
                for result in reply.values():
                    assert not result["failed"], result
                    addresses.append(result["result"]["address"])
            assert len(set(addresses)) == 1
            assert ipaddress.ip_interface(addresses[0]).network.num_addresses == 1
            assert len(list(nb.ipam.ip_addresses.filter(parent=prefix))) == 1
        finally:
            for address in nb.ipam.ip_addresses.filter(parent=prefix):
                address.delete()
            for child in nb.ipam.prefixes.filter(within=prefix):
                child.delete()
            parent.delete()

    nb_version = None

    def setup_method(self):
        pass

    def teardown_method(self):
        pass

    def test_create_ip_by_prefix(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": f"test create ip {rand}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": f"test create ip {rand}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"]["address"], f"Result has no ip {res1['result']}"

            worker, res2 = tuple(create_2.items())[0]
            assert (
                res1["result"]["address"] == res2["result"]["address"]
            ), "Should have been same IP address"
            assert (
                res1["result"]["description"] == res2["result"]["description"]
            ), "Should have been same IP description"

    def test_create_ip_by_prefix_description(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "TEST NEXT IP PREFIX",
                    "description": f"test create ip {rand}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "TEST NEXT IP PREFIX",
                    "description": f"test create ip {rand}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"]["address"], f"Result has no ip {res1['result']}"

            worker, res2 = tuple(create_2.items())[0]
            assert (
                res1["result"]["address"] == res2["result"]["address"]
            ), "Should have been same IP address"
            assert (
                res1["result"]["description"] == res2["result"]["description"]
            ), "Should have been same IP description"

    def test_create_ip_by_prefix_role_and_site(self, nfclient):
        delete_ips("192.168.100.0/24", nfclient)

        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": {
                    "role": "PREFIX_ROLE_1",
                    "site": "NORFAB-LAB",
                },
                "description": f"test create ip by prefix role and site 1st",
            },
        )

        create_2 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": {
                    "role": "PREFIX_ROLE_1",
                    "site": "NORFAB-LAB",
                },
                "description": f"test create ip by prefix role and site 2nd",
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)
        print("create_2")
        pprint.pprint(create_2, width=200)

        for worker, res1 in create_1.items():
            assert res1["failed"] == False, "Allocation failed"
            assert res1["result"]["address"], f"Result has no ip {res1['result']}"

        for worker, res2 in create_2.items():
            assert res2["failed"] == False, "Allocation failed"
            assert res2["result"]["address"], f"Result has no ip {res2['result']}"

    def test_create_ip_by_prefix_multiple(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": f"test create ip {random.randint(1, 1000)}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": f"test create ip {random.randint(1, 1000)}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            worker, res1 = tuple(create_1.items())[0]
            worker, res2 = tuple(create_2.items())[0]

            assert res1["failed"] == False, "Allocation failed"
            assert res2["failed"] == False, "Allocation failed"

            assert res1["result"]["address"] != res2["result"]["address"]
            assert res1["result"]["description"] != res2["result"]["description"]

    def test_create_ip_nonexist_prefix(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "1.2.3.0/24",
                    "description": f"test create ip {random.randint(1, 1000)}",
                },
            )
            pprint.pprint(create_1, width=200)
            worker, res1 = tuple(create_1.items())[0]
            assert res1["failed"] == True, "Allocation not failed"
            assert "Unable to source parent prefix from Netbox" in res1["messages"][0]

    def test_create_ip_by_prefix_device_interface(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "device": "fceos4",
                    "interface": "eth1",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "device": "fceos4",
                    "interface": "eth1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            worker, res1 = tuple(create_1.items())[0]
            worker, res2 = tuple(create_2.items())[0]

            assert res1["failed"] == False, "Allocation failed"
            assert res2["failed"] == False, "Allocation failed"

            assert (
                res1["result"]["address"] == res2["result"]["address"]
            ), "Should be same IP"

    def test_create_ip_by_prefix_description_device_interface(self, nfclient):
        """Reuse the interface IP and update its description without duplicating it."""
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)
        if self.nb_version[0] != 4:
            pytest.skip("device/interface allocation test requires NetBox 4")

        nb = get_pynetbox(nfclient)
        prefix = "198.19.239.0/24"
        interface_name = "NORFAB-IP-REUSE"
        device = nb.dcim.devices.get(name="fceos4")
        assert device is not None, "Seed device fceos4 is missing"
        if (
            list(nb.ipam.prefixes.filter(within_include=prefix))
            or list(nb.ipam.ip_addresses.filter(parent=prefix))
            or nb.dcim.interfaces.get(device="fceos4", name=interface_name)
        ):
            pytest.fail("IP reuse test-owned records already exist")

        nb_prefix = None
        nb_interface = None
        try:
            nb_prefix = nb.ipam.prefixes.create(prefix=prefix)
            nb_interface = nb.dcim.interfaces.create(
                device=device.id, name=interface_name, type="virtual"
            )
            kwargs = {
                "prefix": prefix,
                "device": "fceos4",
                "interface": interface_name,
                "create_peer_ip": False,
            }
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={**kwargs, "description": "foo1"},
            )
            res1 = next(iter(create_1.values()))
            assert res1["failed"] == False, res1
            first_ip = nb.ipam.ip_addresses.get(
                interface_id=nb_interface.id, parent=prefix
            )
            assert first_ip is not None
            assert first_ip.description == "foo1"

            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={**kwargs, "description": "foo2"},
            )
            res2 = next(iter(create_2.values()))
            assert res2["failed"] == False, res2
            assert res1["result"]["address"] == res2["result"]["address"]
            assert res2["result"]["description"] == "foo2"
            assert res2["status"] == "updated"
            existing = list(nb.ipam.ip_addresses.filter(parent=prefix))
            assert len(existing) == 1, "Reuse must not create another IP record"
            assert existing[0].id == first_ip.id
            assert existing[0].assigned_object_id == nb_interface.id
            assert existing[0].description == "foo2"
        finally:
            if nb_prefix is not None:
                for record in nb.ipam.ip_addresses.filter(parent=prefix):
                    record.delete()
            if nb_interface is not None:
                nb_interface.delete()
            if nb_prefix is not None:
                nb_prefix.delete()

    def test_create_ip_with_vrf_tags_tenant_role_dnsname_comments(
        self, nfclient: Any
    ) -> None:
        """Allocate from a dedicated seeded VRF1 pool with metadata."""
        delete_ips("198.19.250.16/30", nfclient)
        try:
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.16/30",
                    "device": "fceos4",
                    "interface": "eth1",
                    "description": "foo1",
                    "vrf": "VRF1",
                    "tags": ["NORFAB", "ACCESS"],
                    "tenant": "NORFAB",
                    "dns_name": "foo1.lab.local",
                    "role": "anycast",
                    "comments": "Some comments",
                    "create_peer_ip": False,
                },
            )
            result = next(iter(reply.values()))
            assert not result["failed"], result
            assert (result["result"]["address"], result["result"]["vrf"]) == (
                "198.19.250.17/30",
                "VRF1",
            )
        finally:
            delete_ips("198.19.250.16/30", nfclient)

    def test_create_ip_non_existing_device(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "device": "does_not_exist",
                    "interface": "eth1",
                    "description": "foo1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            worker, res1 = tuple(create_1.items())[0]

            assert res1["failed"] == True, "Allocation should have failed"

    def test_create_ip_non_existing_interface(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "device": "fce0s4",
                    "interface": "does_not_exist",
                    "description": "foo1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            worker, res1 = tuple(create_1.items())[0]

            assert res1["failed"] == True, "Allocation should have failed"

    def test_create_ip_is_primary(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "device": "fn-ceos-sp-1",
                    "interface": "Ethernet1",
                    "description": "foo1",
                    "is_primary": True,
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            worker, res1 = tuple(create_1.items())[0]

            assert res1["failed"] == False, "Allocation failed"
            assert res1["result"]["address"], "No ip allocated"

    def test_create_ip_dry_run_new_ip(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            # test dry run for new ip
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "device": "fn-ceos-sp-1",
                    "interface": "Ethernet1",
                    "dry_run": True,
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={"prefix": "10.0.0.0/24", "description": "foo", "dry_run": True},
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            worker, res1 = tuple(create_1.items())[0]
            worker, res2 = tuple(create_2.items())[0]

            assert res1["failed"] == False, "Allocation failed"
            assert res1["result"]["address"], "No ip allocated"
            assert res1["dry_run"] is True, "No dry run flag set to true"
            assert res1["status"] == "unchanged", "Unexpected status"

            assert res2["failed"] == False, "Allocation failed"
            assert res2["result"]["address"], "No ip allocated"
            assert res2["dry_run"] is True, "No dry run flag set to true"
            assert res2["status"] == "unchanged", "Unexpected status"

    def test_create_ip_dry_run_existing_ip(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": "foobar",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": "foobar",
                    "role": "anycast",
                    "dry_run": True,
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            worker, res1 = tuple(create_1.items())[0]
            worker, res2 = tuple(create_2.items())[0]

            assert res1["failed"] == False, "Allocation failed"
            assert res1["result"]["address"], "No ip allocated"
            assert res1["dry_run"] is False, "No dry run flag set to true"
            assert res1["status"] == "created", "Unexpected status"

            assert res2["failed"] == False, "Allocation failed"
            assert res2["result"]["address"], "No ip allocated"
            assert res2["dry_run"] is True, "No dry run flag set to true"
            assert res2["status"] == "unchanged", "Unexpected status"

    def test_create_ip_with_nb_instance(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_ips("10.0.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "10.0.0.0/24",
                    "description": "foobar",
                    "instance": "dev",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            worker, res1 = tuple(create_1.items())[0]

            assert res1["failed"] == False, "Allocation failed"
            assert res1["result"]["address"], "No ip allocated"
            assert res1["dry_run"] is False, "No dry run flag set to true"
            assert res1["status"] == "created", "Unexpected status"
            assert "dev" in res1["resources"]

    def test_create_ip_with_branch(self, nfclient: Any) -> None:
        """Allocate from a dedicated seeded VRF1 pool inside a branch."""
        delete_branch("create_ip_1", nfclient)
        try:
            reply = nfclient.run_job(
                "netbox",
                "create_ip",
                workers="any",
                kwargs={
                    "prefix": "198.19.250.20/30",
                    "device": "fceos4",
                    "interface": "eth1",
                    "description": "foo1",
                    "vrf": "VRF1",
                    "tags": ["NORFAB", "ACCESS"],
                    "tenant": "NORFAB",
                    "dns_name": "foo1.lab.local",
                    "role": "anycast",
                    "comments": "Some comments",
                    "create_peer_ip": False,
                    "branch": "create_ip_1",
                },
            )
            result = next(iter(reply.values()))
            assert not result["failed"], result
            assert (result["result"]["address"], result["result"]["vrf"]) == (
                "198.19.250.21/30",
                "VRF1",
            )
            assert result["result"]["branch"] == "create_ip_1"
        finally:
            delete_branch("create_ip_1", nfclient)

    def test_create_ip_with_mask_len(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1",
                "mask_len": 31,
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)
        worker, res1 = tuple(create_1.items())[0]
        assert res1["result"]["address"] == "10.0.0.0/31", "Wrong ip allocated"

    def test_create_ip_with_mask_len_dry_run(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1",
                "mask_len": 31,
                "dry_run": True,
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)
        worker, res1 = tuple(create_1.items())[0]
        # dry run will allocate first ip within /24 as opposed to /31
        assert res1["result"]["address"] == "10.0.0.1/24", "Wrong ip allocated"

    def test_create_ip_check_create_peer_ip(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1.101",
                "mask_len": 31,
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)

        worker, res1 = tuple(create_1.items())[0]

        assert res1["result"]["address"] == "10.0.0.0/31", "Wrong ip allocated"
        assert (
            res1["result"]["peer"]["address"] == "10.0.0.1/31"
        ), "Wrong ip allocated for peer"
        assert (
            res1["result"]["peer"]["device"] == "fceos5"
        ), "Wrong ip allocated for peer"
        assert (
            res1["result"]["peer"]["interface"] == "ae5.101"
        ), "Wrong ip allocated for peer"

    def test_create_ip_check_create_peer_ip_with_branch(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        delete_branch("create_ip_with_peer", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1.101",
                "mask_len": 31,
                "branch": "create_ip_with_peer",
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)

        worker, res1 = tuple(create_1.items())[0]

        assert res1["result"]["address"] == "10.0.0.0/31", "Wrong ip allocated"
        assert res1["result"]["branch"] == "create_ip_with_peer", "Wrong branch"
        assert (
            res1["result"]["peer"]["address"] == "10.0.0.1/31"
        ), "Wrong ip allocated for peer"
        assert (
            res1["result"]["peer"]["device"] == "fceos5"
        ), "Wrong ip allocated for peer"
        assert (
            res1["result"]["peer"]["interface"] == "ae5.101"
        ), "Wrong ip allocated for peer"

    def test_create_ip_check_skip_create_peer_ip(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1.101",
                "mask_len": 31,
                "create_peer_ip": False,
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)

        worker, res1 = tuple(create_1.items())[0]

        assert res1["result"]["address"] == "10.0.0.0/31", "Wrong ip allocated"
        assert (
            "peer" not in res1["result"]
        ), "SHould have been skipping peer ip creation"

    def test_create_ip_use_peer_ip(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1.101",
                "mask_len": 31,
                "create_peer_ip": False,
            },
        )
        create_2 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos5",
                "interface": "ae5.101",
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)
        print("create_2")
        pprint.pprint(create_2, width=200)

        worker, res1 = tuple(create_1.items())[0]
        worker, res2 = tuple(create_2.items())[0]

        assert res1["result"]["address"] == "10.0.0.0/31", "Wrong ip allocated"
        assert res2["result"]["address"] == "10.0.0.1/31", "Wrong ip allocated"

    def test_create_ip_with_link_peer_dry_run(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1.101",
                "mask_len": 31,
            },
        )
        create_2 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos5",
                "interface": "ae5.101",
                "dry_run": True,
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)
        print("create_2")
        pprint.pprint(create_2, width=200)

        worker, res1 = tuple(create_1.items())[0]
        worker, res2 = tuple(create_2.items())[0]

        assert res1["result"]["address"] == "10.0.0.0/31", "Wrong ip allocated"
        assert res2["result"]["address"] == "10.0.0.1/31", "Wrong ip allocated"

    def test_create_ip_with_link_peer_within_parent(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos4",
                "interface": "Port-Channel1.101",
            },
        )
        create_2 = nfclient.run_job(
            "netbox",
            "create_ip",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "device": "fceos5",
                "interface": "ae5.101",
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)
        print("create_2")
        pprint.pprint(create_2, width=200)

        worker, res1 = tuple(create_1.items())[0]
        worker, res2 = tuple(create_2.items())[0]

        assert res1["result"]["address"] == "10.0.0.1/24", "Wrong ip allocated"
        assert res2["result"]["address"] == "10.0.0.2/24", "Wrong ip allocated"


@pytest.mark.netbox_create_prefix
class TestCreatePrefix:
    @pytest.mark.parametrize("vrf", [None, "VRF1"])
    def test_create_prefix_scopes_vrf(self, nfclient: Any, vrf: str | None) -> None:
        """Allocate and reuse only in the selected VRF despite duplicate CIDRs."""
        nb = get_pynetbox(nfclient)
        if list(nb.ipam.prefixes.filter(within_include="198.19.250.32/29")):
            pytest.fail("prefix VRF test-owned records already exist")
        parents = []
        try:
            parents.append(
                nb.ipam.prefixes.create(
                    prefix="198.19.250.32/29", description="NORFAB PREFIX VRF PARENT"
                )
            )
            parents.append(
                nb.ipam.prefixes.create(
                    prefix="198.19.250.32/29",
                    description="NORFAB PREFIX VRF PARENT",
                    vrf=nb.ipam.vrfs.get(name="VRF1").id,
                )
            )
            foreign = nb.ipam.prefixes.create(
                prefix="198.19.250.32/30",
                description="NORFAB PREFIX VRF CHILD",
                vrf=None if vrf else nb.ipam.vrfs.get(name="VRF1").id,
            )
            foreign_vrf = foreign.vrf.id if foreign.vrf else None
            reply = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "NORFAB PREFIX VRF PARENT",
                    "prefixlen": 30,
                    "description": "NORFAB PREFIX VRF CHILD",
                    "vrf": vrf,
                    "dry_run": True,
                },
            )
            result = next(iter(reply.values()))
            assert not result["failed"], result
            assert (result["dry_run"], result["result"]["prefix"]) == (
                True,
                "198.19.250.32/30",
            )
            assert len(list(nb.ipam.prefixes.filter(within="198.19.250.32/29"))) == 1

            reply = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "198.19.250.32/29",
                    "prefixlen": 30,
                    "description": "NORFAB PREFIX VRF CHILD",
                    "vrf": vrf,
                },
            )
            result = next(iter(reply.values()))
            assert not result["failed"], result
            assert (
                result["status"],
                result["result"]["prefix"],
                result["result"]["vrf"],
            ) == ("created", "198.19.250.32/30", vrf)

            reply = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": {"prefix": "198.19.250.32/29"},
                    "prefixlen": 30,
                    "description": "NORFAB PREFIX VRF CHILD",
                    "vrf": vrf,
                },
            )
            result = next(iter(reply.values()))
            assert not result["failed"], result
            assert result["status"] == "unchanged", result
            assert sorted(
                (item.prefix, item.vrf.name if item.vrf else "")
                for item in nb.ipam.prefixes.filter(within="198.19.250.32/29")
            ) == [("198.19.250.32/30", ""), ("198.19.250.32/30", "VRF1")]
            current = nb.ipam.prefixes.get(id=foreign.id)
            assert (current.vrf.id if current.vrf else None, current.description) == (
                foreign_vrf,
                "NORFAB PREFIX VRF CHILD",
            )
        finally:
            if parents:
                for child in nb.ipam.prefixes.filter(within="198.19.250.32/29"):
                    child.delete()
            for parent in reversed(parents):
                parent.delete()

    nb_version = None

    def test_adds_tags_and_array_custom_fields(self, nfclient: Any) -> None:
        """Add tags and site references through repeated create_prefix calls."""
        nb = get_pynetbox(nfclient)
        parent = "198.19.248.0/24"
        description = "NORFAB PREFIX ARRAY CHILD"
        field_name = "norfab_prefix_array_sites"
        tag_names = ["norfab-prefix-array-a", "norfab-prefix-array-b"]
        site_names = ["NORFAB PREFIX ARRAY SITE A", "NORFAB PREFIX ARRAY SITE B"]
        if (
            list(nb.ipam.prefixes.filter(within_include=parent))
            or list(nb.ipam.prefixes.filter(description=description))
            or nb.extras.custom_fields.get(name=field_name)
            or any(nb.extras.tags.get(name=name) for name in tag_names)
            or any(nb.dcim.sites.get(name=name) for name in site_names)
        ):
            pytest.skip("create prefix array test objects already exist")

        parent_id = None
        try:
            parent_id = nb.ipam.prefixes.create({"prefix": parent}).id
            nb.extras.tags.create(
                [
                    {"name": tag_names[0], "slug": tag_names[0]},
                    {"name": tag_names[1], "slug": tag_names[1]},
                ]
            )
            sites = nb.dcim.sites.create(
                [
                    {"name": site_names[0], "slug": "norfab-prefix-array-site-a"},
                    {"name": site_names[1], "slug": "norfab-prefix-array-site-b"},
                ]
            )
            nb.extras.custom_fields.create(
                {
                    "name": field_name,
                    "type": "multiobject",
                    "object_types": ["ipam.prefix"],
                    "related_object_type": "dcim.site",
                }
            )
            for requested_tags, requested_sites in (
                ([tag_names[0]], [site_names[0]]),
                (tag_names, [site_names[1]]),
                ([], []),
            ):
                response = nfclient.run_job(
                    "netbox",
                    "create_prefix",
                    workers="any",
                    kwargs={
                        "parent": parent,
                        "prefixlen": 28,
                        "description": description,
                        "tags": requested_tags,
                        "custom_fields": {field_name: requested_sites},
                    },
                )
                for result in response.values():
                    assert not result["failed"], result
                child = nb.ipam.prefixes.get(description=description)
                expected_tags = (
                    tag_names[:1] if requested_tags == [tag_names[0]] else tag_names
                )
                expected_sites = (
                    [sites[0].id]
                    if requested_tags == [tag_names[0]]
                    else [site.id for site in sites]
                )
                assert {tag.name for tag in child.tags} == set(expected_tags)
                assert {site["id"] for site in child.custom_fields[field_name]} == set(
                    expected_sites
                )
        finally:
            for child in nb.ipam.prefixes.filter(description=description):
                child.delete()
            if parent_id:
                parent_record = nb.ipam.prefixes.get(parent_id)
                if parent_record:
                    parent_record.delete()
            field = nb.extras.custom_fields.get(name=field_name)
            if field:
                field.delete()
            for name in tag_names:
                tag = nb.extras.tags.get(name=name)
                if tag:
                    tag.delete()
            for name in site_names:
                site = nb.dcim.sites.get(name=name)
                if site:
                    site.delete()

    def test_create_prefix_vlan(self, nfclient):
        """Resolve VID within its group and preserve prefix identity on updates."""
        nb = get_pynetbox(nfclient)
        parent = "198.19.246.0/24"
        group_names = ["NORFAB PREFIX VLAN A", "NORFAB PREFIX VLAN B"]
        if list(nb.ipam.prefixes.filter(within_include=parent)) or any(
            nb.ipam.vlan_groups.get(name=name) for name in group_names
        ):
            pytest.skip("prefix VLAN test data already exists")
        owned = []
        try:
            owned.append(nb.ipam.prefixes.create(prefix=parent))
            group_a = nb.ipam.vlan_groups.create(
                name=group_names[0], slug="norfab-prefix-vlan-a"
            )
            owned.append(group_a)
            group_b = nb.ipam.vlan_groups.create(
                name=group_names[1], slug="norfab-prefix-vlan-b"
            )
            owned.append(group_b)
            vlan_a = nb.ipam.vlans.create(name="PREFIX A", vid=123, group=group_a.id)
            owned.append(vlan_a)
            vlan_b = nb.ipam.vlans.create(name="PREFIX B", vid=123, group=group_b.id)
            owned.append(vlan_b)
            kwargs = {
                "parent": parent,
                "prefixlen": 28,
                "description": "NORFAB PREFIX VLAN CHILD",
                "vlan": 123,
                "vlan_group": group_names[0],
            }
            for dry_run in (True, False, False):
                reply = nfclient.run_job(
                    "netbox",
                    "create_prefix",
                    workers="any",
                    kwargs={**kwargs, "dry_run": dry_run},
                )
                assert reply
                for result in reply.values():
                    assert not result["failed"], result
                    assert not result["errors"], result
                    if dry_run:
                        assert result["diff"]["vlan"] == {
                            "-": None,
                            "+": f"{vlan_a.vid} ({vlan_a.id})",
                        }
                children = list(nb.ipam.prefixes.filter(within=parent))
                assert len(children) == (0 if dry_run else 1)
                if not dry_run:
                    assert children[0].vlan.id == vlan_a.id
            child_id = children[0].id
            kwargs["vlan_group"] = group_names[1]
            for dry_run in (True, False):
                reply = nfclient.run_job(
                    "netbox",
                    "create_prefix",
                    workers="any",
                    kwargs={**kwargs, "dry_run": dry_run},
                )
                assert reply
                for result in reply.values():
                    assert not result["failed"], result
                    assert not result["errors"], result
                    assert result["diff"]["vlan"] == {
                        "-": f"{vlan_a.vid} ({vlan_a.id})",
                        "+": f"{vlan_b.vid} ({vlan_b.id})",
                    }
                children = list(nb.ipam.prefixes.filter(within=parent))
                assert len(children) == 1
                assert children[0].id == child_id
                assert children[0].vlan.id == (vlan_a.id if dry_run else vlan_b.id)
            kwargs.pop("vlan")
            kwargs.pop("vlan_group")
            reply = nfclient.run_job(
                "netbox", "create_prefix", workers="any", kwargs=kwargs
            )
            assert reply
            for result in reply.values():
                assert not result["failed"], result
                assert not result["errors"], result
                assert "vlan" not in result["diff"]
            assert nb.ipam.prefixes.get(id=child_id).vlan.id == vlan_b.id

            for selection in [
                {"vlan": 124, "vlan_group": group_names[0]},
                {"vlan": 123, "vlan_group": "NORFAB PREFIX VLAN MISSING"},
            ]:
                reply = nfclient.run_job(
                    "netbox",
                    "create_prefix",
                    workers="any",
                    kwargs={**kwargs, **selection, "description": "must not allocate"},
                )
                assert reply
                for result in reply.values():
                    assert result["failed"], result
                    assert result["errors"], result
                assert len(list(nb.ipam.prefixes.filter(within=parent))) == 1
        finally:
            if owned:
                for child in nb.ipam.prefixes.filter(within=parent):
                    child.delete()
            for record in reversed(owned):
                record.delete()

    @pytest.mark.parametrize(
        "selection",
        [
            {"vlan": 100},
            {"vlan": 100, "site": "NORFAB-LAB"},
            {"vlan_group": "GROUP"},
            {"vlan": 0, "vlan_group": "GROUP"},
            {"vlan": 4095, "vlan_group": "GROUP"},
            {"vlan": "100", "vlan_group": "GROUP"},
            {"vlan": 100, "vlan_group": ""},
        ],
    )
    def test_create_prefix_invalid_vlan_selection(self, nfclient, selection):
        """A VID requires a group, never a site in place of the group."""
        reply = nfclient.run_job(
            "netbox",
            "create_prefix",
            workers="any",
            kwargs={"parent": "198.19.246.0/24", **selection},
        )
        assert reply
        for result in reply.values():
            assert result["failed"], result
            assert result["errors"], result

    def test_create_prefix(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"][
                    "prefix"
                ], f"Result has no prefix {res1['result']}"

            worker, res2 = tuple(create_2.items())[0]
            assert (
                res1["result"]["prefix"] == res2["result"]["prefix"]
            ), "Should have been same prefix"
            assert (
                res1["result"]["description"] == res2["result"]["description"]
            ), "Should have been same prefix description"

    def test_create_prefix_multiple(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {random.randint(1, 100)}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {random.randint(200, 300)}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"][
                    "prefix"
                ], f"Result has no prefix {res1['result']}"

            worker, res2 = tuple(create_2.items())[0]
            assert (
                res1["result"]["prefix"] != res2["result"]["prefix"]
            ), "Should have been different prefix"

    @pytest.mark.parametrize(
        ("vrf", "lookup_scope"),
        [(None, "the global routing table"), ("VRF1", "VRF 'VRF1'")],
    )
    def test_create_prefix_non_exist_parent(
        self, nfclient: Any, vrf: str | None, lookup_scope: str
    ) -> None:
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.123.0/24",
                    "prefixlen": 30,
                    "vrf": vrf,
                    "dry_run": True,
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == True, "Allocation not failed"
                assert (
                    f"Unable to source parent prefix from Netbox - 10.1.123.0/24 in {lookup_scope}"
                    in res1["messages"][0]
                )

    def test_create_prefix_with_vrf(self, nfclient):
        """Should create single prefix and handle deduplication within vrf"""
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.2.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "vrf": "VRF1",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "vrf": "VRF1",
                },
            )
            create_3 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand+1}",
                    "vrf": "VRF1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)
            print("create_3")
            pprint.pprint(create_3, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"][
                    "prefix"
                ], f"Result has no prefix {res1['result']}"

            worker, res1 = tuple(create_1.items())[0]
            worker, res2 = tuple(create_2.items())[0]
            worker, res3 = tuple(create_3.items())[0]
            assert (
                res1["result"]["prefix"] == res2["result"]["prefix"]
            ), "Should have been same prefix"
            assert (
                res1["result"]["prefix"] != res3["result"]["prefix"]
            ), "Should have been different prefix"

    def test_create_prefix_with_parent_vrf_mismatch(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "vrf": "VRF1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == True, "Allocation not failed"
                assert "NetboxAllocationError" in res1["errors"][0]

    def test_create_prefix_by_parent_prefix_name(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "TEST CREATE PREFIXES",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "TEST CREATE PREFIXES",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"][
                    "prefix"
                ], f"Result has no prefix {res1['result']}"

            worker, res2 = tuple(create_2.items())[0]
            assert (
                res1["result"]["prefix"] == res2["result"]["prefix"]
            ), "Should have been same prefix"
            assert (
                res1["result"]["description"] == res2["result"]["description"]
            ), "Should have been same prefix description"

    def test_create_prefix_by_parent_prefix_dictionary(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": {"description": "TEST CREATE PREFIXES"},
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": {"description": "TEST CREATE PREFIXES"},
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"][
                    "prefix"
                ], f"Result has no prefix {res1['result']}"

            worker, res2 = tuple(create_2.items())[0]
            assert (
                res1["result"]["prefix"] == res2["result"]["prefix"]
            ), "Should have been same prefix"
            assert (
                res1["result"]["description"] == res2["result"]["description"]
            ), "Should have been same prefix description"

    def test_create_prefix_within_vrf_by_parent_prefix_name(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.2.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "TEST CREATE PREFIXES WITH VRF",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "vrf": "VRF1",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "TEST CREATE PREFIXES WITH VRF",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "vrf": "VRF1",
                },
            )
            create_3 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "TEST CREATE PREFIXES WITH VRF",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand+1}",
                    "vrf": "VRF1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)
            print("create_3")
            pprint.pprint(create_3, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["result"][
                    "prefix"
                ], f"Result has no prefix {res1['result']}"

            worker, res1 = tuple(create_1.items())[0]
            worker, res2 = tuple(create_2.items())[0]
            worker, res3 = tuple(create_3.items())[0]

            assert (
                res1["result"]["prefix"] == res2["result"]["prefix"]
            ), "Should have been same prefix"
            assert (
                res1["result"]["description"] == res2["result"]["description"]
            ), "Should have been same prefix description"
            assert (
                res1["result"]["prefix"] != res3["result"]["prefix"]
            ), "Should have been different prefix"

    def test_create_prefix_dry_run_empty_parent(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "dry_run": True,
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["dry_run"] == True
                assert res1["status"] == "unchanged"
                assert res1["result"]["prefix"] == "10.1.0.0/30"

    def test_create_prefix_dry_run_parent_has_children(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 31,
                    "description": f"test create prefix {rand}",
                },
            )
            create_dry_run = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand+1}",
                    "dry_run": True,
                },
            )
            print("create_dry_run")
            pprint.pprint(create_dry_run, width=200)

            for worker, res1 in create_dry_run.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["dry_run"] == True
                assert res1["status"] == "unchanged"
                assert res1["result"]["prefix"] == "10.1.0.4/30"

    def test_create_prefix_dry_run_prefix_exists(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            create_dry_run = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "dry_run": True,
                },
            )
            print("create_dry_run")
            pprint.pprint(create_dry_run, width=200)

            for worker, res1 in create_dry_run.items():
                assert res1["failed"] == False, "Allocation failed"
                assert res1["dry_run"] == True
                assert res1["status"] == "unchanged"
                assert res1["result"]["prefix"] == "10.1.0.0/30"

    def test_create_prefix_test_length_mismatch(self, nfclient):
        """We creating first prefix, next creating prefix with same
        description but different prefix length"""
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.1.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 31,
                    "description": f"test create prefix {rand}",
                },
            )
            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.1.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            for worker, res in create_2.items():
                assert res["failed"] == True, "Allocation not failed"
                assert "NetboxAllocationError" in res["errors"][0]

    def test_create_prefix_with_attributes(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.2.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "site": "NORFAB-LAB",
                    "tenant": "NORFAB",
                    "role": "PREFIX_ROLE_1",
                    "comments": "Some important comment",
                    "vrf": "VRF1",
                    "tags": ["NORFAB"],
                    "status": "reserved",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation failed"
                assert all(
                    k in res1["diff"]
                    for k in [
                        "comments",
                        "description",
                        "role",
                        "site",
                        "status",
                        "tags",
                        "tenant",
                    ]
                )

            # retrieve created prefix details from Netbox
            nb_prefix = nfclient.run_job(
                "netbox",
                "rest",
                workers="any",
                kwargs={
                    "method": "get",
                    "api": "/ipam/prefixes/",
                    "params": {"prefix": res1["result"]["prefix"]},
                },
            )
            print("nb_prefix:")
            pprint.pprint(nb_prefix, width=200)
            worker, created_prefix = tuple(nb_prefix.items())[0]
            created_prefix = created_prefix["result"]["results"][0]

            assert created_prefix["role"]["name"] == "PREFIX_ROLE_1"
            assert created_prefix["scope"]["name"] == "NORFAB-LAB"
            assert created_prefix["tags"][0]["name"] == "NORFAB"
            assert created_prefix["tenant"]["name"] == "NORFAB"
            assert created_prefix["vrf"]["name"] == "VRF1"
            assert created_prefix["description"]
            assert created_prefix["comments"]

    def test_create_prefix_with_attributes_updates(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_prefixes_within("10.2.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "vrf": "VRF1",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "site": "NORFAB-LAB",
                    "tenant": "NORFAB",
                    "role": "PREFIX_ROLE_1",
                    "comments": "Some important comment",
                    "tags": ["NORFAB"],
                    "status": "reserved",
                },
            )
            # Stop here if initial allocation fails, before testing updates.
            for result in create_1.values():
                assert not result["failed"], result

            create_2 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "vrf": "VRF1",
                    "description": f"test create prefix {rand}",
                    "site": "SALTNORNIR-LAB",
                    "tenant": "SALTNORNIR",
                    "role": "PREFIX_ROLE_2",
                    "comments": "Some important comments updates",
                    "tags": ["ACCESS"],
                    "status": "active",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)
            print("create_2")
            pprint.pprint(create_2, width=200)

            # verify has changes
            for worker, res1 in create_2.items():
                assert res1["failed"] == False, "Allocation failed"
                assert all(
                    k in res1["diff"]
                    for k in [
                        "comments",
                        "role",
                        "site",
                        "status",
                        "tags",
                        "tenant",
                    ]
                )

            # retrieve created prefix details from Netbox
            nb_prefix = nfclient.run_job(
                "netbox",
                "rest",
                workers="any",
                kwargs={
                    "method": "get",
                    "api": "/ipam/prefixes/",
                    "params": {"prefix": res1["result"]["prefix"]},
                },
            )
            print("nb_prefix:")
            pprint.pprint(nb_prefix, width=200)
            worker, created_prefix = tuple(nb_prefix.items())[0]
            created_prefix = created_prefix["result"]["results"][0]

            assert created_prefix["role"]["name"] == "PREFIX_ROLE_2"
            assert created_prefix["scope"]["name"] == "SALTNORNIR-LAB"
            for tag in created_prefix["tags"]:
                assert tag["name"] == "NORFAB" or tag["name"] == "ACCESS"
            assert created_prefix["tenant"]["name"] == "SALTNORNIR"
            assert created_prefix["vrf"]["name"] == "VRF1"
            assert created_prefix["description"] == f"test create prefix {rand}"
            assert created_prefix["comments"] == "Some important comments updates"

    def test_create_prefix_with_branch(self, nfclient):
        if self.nb_version is None:
            self.nb_version = get_nb_version(nfclient)

        delete_branch("create_prefix_1", nfclient)
        delete_prefixes_within("10.2.0.0/24", nfclient)

        rand = random.randint(1, 1000)
        if self.nb_version[0] == 4:
            create_1 = nfclient.run_job(
                "netbox",
                "create_prefix",
                workers="any",
                kwargs={
                    "parent": "10.2.0.0/24",
                    "prefixlen": 30,
                    "description": f"test create prefix {rand}",
                    "site": "NORFAB-LAB",
                    "tenant": "NORFAB",
                    "role": "PREFIX_ROLE_1",
                    "comments": "Some important comment",
                    "vrf": "VRF1",
                    "tags": ["NORFAB"],
                    "status": "reserved",
                    "branch": "create_prefix_1",
                },
            )
            print("create_1")
            pprint.pprint(create_1, width=200)

            for worker, res1 in create_1.items():
                assert res1["failed"] == False, "Allocation with branch failed"
                assert (
                    res1["result"]["branch"] == "create_prefix_1"
                ), "No branch details in result"


@pytest.mark.netbox_create_ip_bulk
class TestCreateIPBulk:
    nb_version = None

    def test_create_ip_bulk(self, nfclient):
        delete_prefixes_within("10.0.0.0/24", nfclient)
        delete_ips("10.0.0.0/24", nfclient)
        create_1 = nfclient.run_job(
            "netbox",
            "create_ip_bulk",
            workers="any",
            kwargs={
                "prefix": "10.0.0.0/24",
                "devices": ["fceos4", "fceos5"],
                "interface_regex": "eth103.0|eth11.123|Port-Channel1.101|ae5.101",
                "mask_len": 31,
            },
        )
        print("create_1")
        pprint.pprint(create_1, width=200)

        for worker, res1 in create_1.items():
            assert res1["failed"] == False, "Allocation failed"
            assert res1["result"] == {
                "fceos4": {
                    "Port-Channel1.101": {
                        "address": "10.0.0.0/31",
                        "description": "",
                        "device": "fceos4",
                        "interface": "Port-Channel1.101",
                        "peer": {
                            "address": "10.0.0.1/31",
                            "description": "",
                            "device": "fceos5",
                            "interface": "ae5.101",
                            "vrf": "None",
                        },
                        "vrf": "None",
                    },
                    "eth103.0": {
                        "address": "10.0.0.2/31",
                        "description": "",
                        "device": "fceos4",
                        "interface": "eth103.0",
                        "peer": {
                            "address": "10.0.0.3/31",
                            "description": "",
                            "device": "fceos5",
                            "interface": "eth103",
                            "vrf": "None",
                        },
                        "vrf": "None",
                    },
                    "eth11.123": {
                        "address": "10.0.0.4/31",
                        "description": "",
                        "device": "fceos4",
                        "interface": "eth11.123",
                        "peer": {
                            "address": "10.0.0.5/31",
                            "description": "",
                            "device": "fceos5",
                            "interface": "eth11.123",
                            "vrf": "None",
                        },
                        "vrf": "None",
                    },
                },
                "fceos5": {
                    "ae5.101": {
                        "address": "10.0.0.1/31",
                        "description": "",
                        "device": "fceos5",
                        "interface": "ae5.101",
                        "vrf": "None",
                    },
                    "eth11.123": {
                        "address": "10.0.0.5/31",
                        "description": "",
                        "device": "fceos5",
                        "interface": "eth11.123",
                        "vrf": "None",
                    },
                },
            }
