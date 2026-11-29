"""gNMI integration tests against the cEOS lab through nfclient."""

import pytest

pytestmark = [pytest.mark.nornir, pytest.mark.nornir_gnmi]


class TestGnmiGet:
    @pytest.mark.parametrize(
        "worker,hosts",
        [
            ("nornir-worker-1", ["ceos-spine-1", "ceos-spine-2"]),
            ("nornir-worker-2", ["ceos-leaf-1", "ceos-leaf-2", "ceos-leaf-3"]),
        ],
    )
    def test_gnmi_get(self, nfclient: object, worker: str, hosts: list[str]) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_get",
            workers=worker,
            kwargs={
                "path": ["/system/config/hostname"],
                "datatype": "config",
                "FL": hosts,
                "on_failed": True,
                "run_connect_retry": 0,
                "run_task_retry": 0,
            },
        )[worker]
        assert result["failed"] is False, result
        assert set(result["result"]) == set(hosts), result
        for host in hosts:
            reply = result["result"][host]["get"]
            assert reply["notification"], reply
            assert any(
                update["val"] == host
                for notification in reply["notification"]
                for update in notification["update"]
            ), reply

    def test_gnmi_get_no_match(self, nfclient: object) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_get",
            workers="nornir-worker-1",
            kwargs={"path": ["/system"], "FL": ["no-such-gnmi-host"]},
        )["nornir-worker-1"]
        assert result["status"] == "no_match", result
        assert result["result"] == {}, result

    @pytest.mark.parametrize(
        "getter,node",
        [
            ("openconfig_system", "system"),
            ("openconfig_interfaces", "interfaces"),
            ("openconfig_lldp", "lldp"),
            ("openconfig_platform", "components"),
        ],
    )
    def test_gnmi_get_shortcuts(self, nfclient: object, getter: str, node: str) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_get",
            workers="nornir-worker-1",
            kwargs={getter: True, "FL": ["ceos-spine-1"], "on_failed": True},
        )["nornir-worker-1"]
        assert result["failed"] is False, result
        notifications = result["result"]["ceos-spine-1"]["get"]["notification"]
        assert notifications, result
        assert node in str(notifications), result


class TestGnmiSet:
    def test_gnmi_set_no_match(self, nfclient: object) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_set",
            workers="nornir-worker-1",
            kwargs={
                "delete": ["/interfaces/interface[name=Loopback9999]"],
                "FL": ["no-such-gnmi-host"],
            },
        )["nornir-worker-1"]
        assert result["status"] == "no_match", result
        assert result["result"] == {}, result

    def test_gnmi_set_operations(self, nfclient: object) -> None:
        """Create only unused test-owned loopbacks, read back changes, and remove them."""
        common = {
            "FL": ["ceos-spine-1"],
            "on_failed": True,
            "run_task_retry": 0,
        }
        names = [f"Loopback{1983 + offset}" for offset in range(3)]
        paths = [f"openconfig:/interfaces/interface[name={name}]" for name in names]
        try:
            before = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
            )["nornir-worker-1"]
            assert before["failed"] is False, before
            existing = [name for name in names if name in str(before["result"])]
            assert not existing, f"test loopbacks already exist: {existing}"
            created = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "update": [
                        [
                            path + "/config",
                            {
                                "name": name,
                                "type": "iana-if-type:softwareLoopback",
                                "description": "norfab-gnmi-created",
                            },
                        ]
                        for path, name in zip(paths, names)
                    ],
                },
            )["nornir-worker-1"]
            assert created["failed"] is False, created
            record = created["result"]["ceos-spine-1"]["set"]
            assert record["response"], record
            readback = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "path": [path + "/config" for path in paths],
                    "datatype": "config",
                },
            )["nornir-worker-1"]
            assert readback["failed"] is False, readback
            assert "norfab-gnmi-created" in str(readback["result"]), readback
            replaced = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "replace": [
                        [
                            paths[0] + "/config",
                            {
                                "name": names[0],
                                "type": "iana-if-type:softwareLoopback",
                                "description": "norfab-gnmi-replaced",
                            },
                        ]
                    ],
                },
            )["nornir-worker-1"]
            assert replaced["failed"] is False, replaced
            readback = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "path": [paths[0] + "/config"], "datatype": "config"},
            )["nornir-worker-1"]
            assert readback["failed"] is False, readback
            assert "norfab-gnmi-replaced" in str(readback["result"]), readback
            combined = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "prefix": "openconfig:/interfaces",
                    "update": "nf://gnmi/combined_update.yaml",
                    "replace": "nf://gnmi/combined_replace.yaml",
                    "delete": "nf://gnmi/combined_delete.yaml",
                },
            )["nornir-worker-1"]
            assert combined["failed"] is False, combined
            readback = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
            )["nornir-worker-1"]
            assert readback["failed"] is False, readback
            assert "norfab-gnmi-combined" in str(readback["result"]), readback
            assert "norfab-gnmi-combined-replace" in str(readback["result"]), readback
            assert names[1] not in str(readback["result"]), readback
        finally:
            cleanup = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={**common, "delete": paths},
            )["nornir-worker-1"]
            assert cleanup["failed"] is False, cleanup
            after = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
            )["nornir-worker-1"]
            assert after["failed"] is False, after
            assert all(name not in str(after["result"]) for name in names), after

    @pytest.mark.parametrize("delete_task", ["gnmi_set", "gnmi_delete"])
    def test_gnmi_files(
        self,
        nfclient: object,
        delete_task: str,
    ) -> None:
        common = {"FL": ["ceos-spine-1"], "on_failed": True, "run_task_retry": 0}
        cleanup_kwargs = {
            **common,
            "path": ["openconfig:/interfaces/interface[name=Loopback1997]"],
        }
        get_kwargs = {**common, "openconfig_interfaces": True, "datatype": "config"}
        try:
            before = nfclient.run_job(
                "nornir", "gnmi_get", workers="nornir-worker-1", kwargs=get_kwargs
            )["nornir-worker-1"]
            assert before["failed"] is False, before
            assert "Loopback1997" not in str(before["result"]), before
            updated = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={**common, "update": "nf://gnmi/update.yaml"},
            )["nornir-worker-1"]
            assert updated["failed"] is False, updated
            readback = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "path": "nf://gnmi/get.json", "datatype": "config"},
            )["nornir-worker-1"]
            assert readback["failed"] is False, readback
            assert "norfab-file-update" in str(readback["result"]), readback
            replaced = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "replace": "nf://gnmi/replace.json",
                    "target": "ceos-spine-1",
                },
            )["nornir-worker-1"]
            assert replaced["failed"] is False, replaced
            readback = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "path": "nf://gnmi/get.json", "datatype": "config"},
            )["nornir-worker-1"]
            assert readback["failed"] is False, readback
            assert "norfab-file-replace" in str(readback["result"]), readback
            delete_arg = "delete" if delete_task == "gnmi_set" else "path"
            deleted = nfclient.run_job(
                "nornir",
                delete_task,
                workers="nornir-worker-1",
                kwargs={**common, delete_arg: "nf://gnmi/delete.yaml"},
            )["nornir-worker-1"]
            assert deleted["failed"] is False, deleted
            after = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
            )["nornir-worker-1"]
            assert after["failed"] is False, after
            assert "Loopback1997" not in str(after["result"]), after
        finally:
            cleanup = nfclient.run_job(
                "nornir",
                "gnmi_delete",
                workers="nornir-worker-1",
                kwargs=cleanup_kwargs,
            )["nornir-worker-1"]
            assert cleanup["failed"] is False, cleanup
            remaining = nfclient.run_job(
                "nornir", "gnmi_get", workers="nornir-worker-1", kwargs=get_kwargs
            )["nornir-worker-1"]
            assert remaining["failed"] is False, remaining
            assert "Loopback1997" not in str(remaining["result"]), remaining


class TestGnmiDelete:
    def test_gnmi_delete_no_match(self, nfclient: object) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_delete",
            workers="nornir-worker-1",
            kwargs={"path": ["/interfaces"], "FL": ["no-such-gnmi-host"]},
        )["nornir-worker-1"]
        assert result["status"] == "no_match", result
        assert result["result"] == {}, result

    def test_gnmi_delete(self, nfclient: object) -> None:
        common = {"FL": ["ceos-spine-1"], "on_failed": True, "run_task_retry": 0}
        path = "openconfig:/interfaces/interface[name=Loopback1996]"
        before = nfclient.run_job(
            "nornir",
            "gnmi_get",
            workers="nornir-worker-1",
            kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
        )["nornir-worker-1"]
        assert before["failed"] is False, before
        assert "Loopback1996" not in str(before["result"]), before
        try:
            created = nfclient.run_job(
                "nornir",
                "gnmi_set",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "update": [
                        [
                            path + "/config",
                            {
                                "name": "Loopback1996",
                                "type": "iana-if-type:softwareLoopback",
                                "description": "norfab-delete-test",
                            },
                        ]
                    ],
                },
            )["nornir-worker-1"]
            assert created["failed"] is False, created
            readback = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
            )["nornir-worker-1"]
            assert readback["failed"] is False, readback
            assert "norfab-delete-test" in str(readback["result"]), readback
            deleted = nfclient.run_job(
                "nornir",
                "gnmi_delete",
                workers="nornir-worker-1",
                kwargs={
                    **common,
                    "prefix": "openconfig:/interfaces",
                    "path": ["interface[name=Loopback1996]"],
                },
            )["nornir-worker-1"]
            assert deleted["failed"] is False, deleted
            assert deleted["task"] == "nornir-worker-1:gnmi_delete", deleted
            assert deleted["result"]["ceos-spine-1"]["set"]["response"], deleted
            after = nfclient.run_job(
                "nornir",
                "gnmi_get",
                workers="nornir-worker-1",
                kwargs={**common, "openconfig_interfaces": True, "datatype": "config"},
            )["nornir-worker-1"]
            assert after["failed"] is False, after
            assert "Loopback1996" not in str(after["result"]), after
        finally:
            cleanup = nfclient.run_job(
                "nornir",
                "gnmi_delete",
                workers="nornir-worker-1",
                kwargs={**common, "path": [path]},
            )["nornir-worker-1"]
            assert cleanup["failed"] is False, cleanup


class TestGnmiGetCapabilities:
    @pytest.mark.parametrize(
        "worker,hosts",
        [
            ("nornir-worker-1", {"ceos-spine-1", "ceos-spine-2"}),
            ("nornir-worker-2", {"ceos-leaf-1", "ceos-leaf-2", "ceos-leaf-3"}),
        ],
    )
    def test_gnmi_get_capabilities(
        self, nfclient: object, worker: str, hosts: set[str]
    ) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_get_capabilities",
            workers=worker,
            kwargs={
                "FL": sorted(hosts),
                "on_failed": True,
            },
        )[worker]
        assert result["failed"] is False, result
        assert set(result["result"]) == hosts, result
        for value in result["result"].values():
            reply = value["capabilities"]
            assert reply["gnmi_version"], reply
            assert reply["supported_encodings"], reply
            assert any(
                model["name"] == "openconfig-interfaces"
                for model in reply["supported_models"]
            ), reply

    def test_gnmi_get_capabilities_no_match(self, nfclient: object) -> None:
        result = nfclient.run_job(
            "nornir",
            "gnmi_get_capabilities",
            workers="nornir-worker-1",
            kwargs={"FL": ["no-such-gnmi-host"]},
        )["nornir-worker-1"]
        assert result["status"] == "no_match", result
        assert result["result"] == {}, result
