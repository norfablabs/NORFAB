import ipaddress
import logging
from typing import Any, Union

from jinja2 import Environment, StrictUndefined, TemplateError

from norfab.core.worker import Job, Task
from norfab.models import Result

from .netbox_models import (
    NetboxFastApiArgs,
    SyncVrrpInput,
    SyncVrrpResult,
)
from .netbox_worker_utilities import review_sync_task_result

log = logging.getLogger(__name__)

VRRP_PROTOCOLS = {"vrrpv2": "vrrp2", "vrrpv3": "vrrp3"}
IP_ROLES_ALLOW_DUPLICATES = {"anycast", "vip", "vrrp", "hsrp", "glbp", "carp"}
VRRP_NAME_TEMPLATE = "{{ device.name }}_{{ interface }}_VRRP{{ group_id }}"
VRRP_NAME_TEMPLATE_ENV = Environment(undefined=StrictUndefined, autoescape=False)


class NetboxFhrpTasks:
    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=SyncVrrpInput,
        output=SyncVrrpResult,
        mcp={
            "annotations": {
                "title": "Sync VRRP",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def sync_vrrp(
        self,
        job: Job,
        instance: Union[None, str] = None,
        dry_run: bool = False,
        with_approval: bool = False,
        timeout: int = 600,
        devices: Union[None, list] = None,
        branch: Union[None, str] = None,
        name_template: str = VRRP_NAME_TEMPLATE,
        vip_use_vrf: bool = False,
        **kwargs: Any,
    ) -> Result:
        """Update NetBox VRRP groups and virtual IPs from live device data.

        Create missing records and update group names, authentication, VIP roles,
        and interface priorities. Support the same VIP in different VRFs.
        Existing records are never deleted. Existing VIP masks and VRFs are
        preserved, and synchronized VIPs receive the role ``vrrp``.
        Eligible unassigned IPs are reused. IPs assigned elsewhere with anycast,
        VIP, VRRP, HSRP, GLBP, or CARP roles permit separate VIP creation and
        retain their existing roles and assignments.

        Args:
            job: NorFab job object.
            instance: NetBox instance. Defaults to the worker's default instance.
            dry_run: Preview changes without applying them.
            with_approval: Ask for approval before applying changes.
            timeout: Seconds allowed for device lookup and live data collection.
            devices: Device names present in both NetBox and Nornir.
            branch: Optional NetBox Branching plugin branch name.
            name_template: Jinja2 text or an ``nf://`` file for group names.
                Defaults to ``{{ device.name }}_{{ interface }}_VRRP{{ group_id }}``.
                Groups with peers outside the selection keep their names.
            vip_use_vrf: Set new VIPs to the live interface VRF. Defaults to False
                (global). Named VRFs must already exist. Existing VIPs keep their
                VRFs regardless of this setting.
            **kwargs: Nornir host filters, combined with the device names.

        Returns:
            Result: Live results report per-device ``created``, ``updated``,
            ``deleted``, and ``in_sync`` lists for groups, VIPs, and assignments.
            The per-device comparison in ``diff`` uses ``create``, ``update``,
            ``delete``, and ``in_sync``. Dry runs and declined reviews return
            that same comparison in ``result``. Deletion candidates are retained.
            Errors describe collection failures, missing objects, IP ownership
            conflicts, ambiguous group matches, or invalid live virtual addresses.
            Records with missing or invalid virtual addresses are reported and
            skipped while valid records continue to synchronize.
            Devices without a VRRP parser are listed in ``resources_unsupported``.
        """
        instance = instance or self.default_instance
        ret = Result(
            task=f"{self.name}:sync_vrrp",
            result={},
            resources=[instance],
            dry_run=dry_run,
            diff={},
        )
        job.event(f"starting VRRP sync using NetBox instance '{instance}'")
        # Check and skip devices that have no matching Nornir hosts.
        job.event("resolving devices from Nornir filters")
        nornir_hosts = []
        if kwargs:
            nornir_hosts.extend(self.get_nornir_hosts(kwargs, timeout))
        if devices:
            nornir_hosts.extend(self.get_nornir_hosts({"FL": devices}, timeout))
        unavailable_devices = sorted(set(devices or []) - set(nornir_hosts))
        if unavailable_devices:
            msg = (
                "devices not found in responding Nornir inventories, skipping: "
                f"{', '.join(unavailable_devices)}"
            )
            log.error(msg)
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
            ret.resources_failed.extend(unavailable_devices)
        if not nornir_hosts:
            msg = "no devices matched Nornir inventory"
            log.error(msg)
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
            ret.failed = True
            return ret
        devices = sorted(set(nornir_hosts))

        nb = self._get_pynetbox(instance, branch=branch, job=job)

        # Resolve templates and selected interfaces before collecting live data.
        name_template = name_template or VRRP_NAME_TEMPLATE
        if self.is_url(name_template):
            name_template = self.fetch_file(name_template, raise_on_fail=True).strip()
        try:
            template = VRRP_NAME_TEMPLATE_ENV.from_string(name_template)
        except TemplateError as exc:
            ret.errors.append(f"invalid VRRP group name template: {exc}")
            ret.failed = True
            return ret
        nb_devices = {
            device.name: device
            for device in self.bulk_filter(
                nb.dcim.devices,
                name=devices,
                fields="id,name,platform,role,device_type,site",
            )
        }
        for device in devices:
            if device not in nb_devices:
                ret.errors.append(f"device '{device}' not found in NetBox")
                ret.resources_failed.append(device)
        devices = [device for device in devices if device in nb_devices]
        if not devices:
            ret.failed = True
            return ret
        interfaces = {
            interface.id: interface
            for interface in self.bulk_filter(
                nb.dcim.interfaces,
                device_id=[nb_devices[name].id for name in devices],
                fields="id,name,device,vrf",
            )
        }
        interface_ids = {
            (interface.device.name, interface.name): interface_id
            for interface_id, interface in interfaces.items()
        }

        # Normalize live records and match them to NetBox interfaces.
        job.event("collecting live VRRP data")
        parsed = self.client.run_job(
            "nornir",
            "parse_ttp",
            workers="all",
            kwargs={"get": "vrrp", "FL": devices},
            timeout=timeout,
        )
        ret.resources_unsupported = sorted(
            {
                device
                for data in parsed.values()
                for device in data["resources_unsupported"]
            }
        )
        live = {}
        seen = set()
        incomplete = set()
        for worker, data in parsed.items():
            ret.messages.extend(data["messages"])
            worker_failures = data["resources_failed"]
            ret.resources_failed.extend(worker_failures)
            reportable_failures = set(worker_failures).difference(
                ret.resources_unsupported
            )
            if data["failed"]:
                msg = (
                    f"{worker} - failed parse VRRP job for devices "
                    f"{', '.join(sorted(reportable_failures)) or 'unknown'}"
                )
                ret.errors.append(msg)
                log.warning(msg)
                job.event(msg, severity="WARNING")
                continue
            if reportable_failures:
                msg = (
                    f"{worker} failed to fetch VRRP data from devices "
                    f"{', '.join(sorted(reportable_failures))}"
                )
                job.event(msg, severity="ERROR")
                log.error(f"{self.name} - {msg}")
                ret.errors.append(msg)
            for device, records in data["result"].items():
                if device not in devices or device in ret.resources_unsupported:
                    continue
                seen.add(device)
                for record in records:
                    interface = record["interface"]
                    interface_id = interface_ids.get((device, interface))
                    if interface_id is None:
                        ret.errors.append(
                            f"interface '{device}:{interface}' not found in NetBox"
                        )
                        incomplete.add(device)
                        continue
                    group_id = record["group"]
                    protocol = VRRP_PROTOCOLS[record["protocol"]]
                    try:
                        virtual_address = str(
                            record.get("virtual_address") or ""
                        ).strip()
                        if not virtual_address:
                            raise ValueError(f"{interface} virtual address is missing")
                        vrrp_vip_identity = str(
                            ipaddress.ip_interface(virtual_address).ip
                        )
                    except (KeyError, TypeError, ValueError) as exc:
                        msg = f"device '{device}' returned invalid VRRP data: {exc}"
                        job.event(msg, severity="ERROR")
                        log.error(f"{self.name} - Sync VRRP: {msg}")
                        ret.errors.append(msg)
                        incomplete.add(device)
                        continue
                    auth = record["authentication_type"]
                    if auth in ("text", "simple", "plain", "cleartext"):
                        auth = "plaintext"
                    vrrp_interface_identity = f"{interface}:{protocol}:{group_id}"
                    live[(device, vrrp_interface_identity)] = dict(
                        record,
                        protocol=protocol,
                        virtual_address=vrrp_vip_identity,
                        authentication_type=auth,
                        interface_id=interface_id,
                    )
        missing = set(devices).difference(
            seen, ret.resources_failed, ret.resources_unsupported
        )
        for device in sorted(missing):
            ret.errors.append(f"device '{device}' is missing a live VRRP result")
        ret.resources_failed = sorted(set(ret.resources_failed) | missing | incomplete)
        if set(devices).issubset(ret.resources_unsupported):
            ret.failed = bool(ret.errors)
            return ret
        peers = {}
        # Sort peers so a shared group's name always uses the same first peer.
        for member, data in sorted(live.items()):
            vrrp_peer_identity = (
                data["protocol"],
                data["group"],
                data["virtual_address"],
                data["vrf"],
            )
            peers.setdefault(vrrp_peer_identity, []).append(member)

        # Discover relevant groups from selected assignments and matching VIP owners.
        job.event("loading NetBox VRRP groups, VIPs, and memberships")
        assignments = {
            device: {} for device in devices if device not in ret.resources_unsupported
        }
        selected_assignments = self.bulk_filter(
            nb.ipam.fhrp_group_assignments,
            device=list(assignments),
            fields="id,group,interface_type,interface_id,priority",
        )
        addresses = sorted({data["virtual_address"] for data in live.values()})
        matching_ips = (
            self.bulk_filter(
                nb.ipam.ip_addresses,
                address=addresses,
                fields="id,address,role,vrf,assigned_object_type,assigned_object_id",
            )
            if addresses
            else []
        )
        group_ids = {item.group.id for item in selected_assignments}
        group_ids.update(
            ip.assigned_object_id
            for ip in matching_ips
            if ip.assigned_object_type == "ipam.fhrpgroup"
            and ip.assigned_object_id is not None
        )
        groups = {}
        if group_ids:
            for group in self.bulk_filter(
                nb.ipam.fhrp_groups,
                id=sorted(group_ids),
                fields="id,name,protocol,group_id,auth_type",
            ):
                if group.protocol not in VRRP_PROTOCOLS.values():
                    continue
                groups[f"group:{group.id}"] = dict(
                    id=group.id,
                    data=dict(
                        name=group.name,
                        protocol=group.protocol,
                        group_id=group.group_id,
                        auth_type=group.auth_type,
                    ),
                    vrfs=set(),
                    shared=False,
                    vips={},
                )
        owned_ips = (
            self.bulk_filter(
                nb.ipam.ip_addresses,
                assigned_object_type="ipam.fhrpgroup",
                assigned_object_id=[group["id"] for group in groups.values()],
                fields="id,address,role,vrf,assigned_object_type,assigned_object_id",
            )
            if groups
            else []
        )
        memberships = (
            self.bulk_filter(
                nb.ipam.fhrp_group_assignments,
                group_id=[group["id"] for group in groups.values()],
                fields="id,group,interface_type,interface_id",
            )
            if groups
            else []
        )
        # Keep API fields ready for comparison, with the update ID alongside.
        for item in selected_assignments:
            vrrp_group_identity = f"group:{item.group.id}"
            if (
                item.interface_type != "dcim.interface"
                or vrrp_group_identity not in groups
            ):
                continue
            interface = interfaces[item.interface_id]
            fields = groups[vrrp_group_identity]["data"]
            vrrp_interface_identity = (
                f"{interface.name}:{fields['protocol']}:{fields['group_id']}"
            )
            assignments[interface.device.name][vrrp_interface_identity] = dict(
                id=item.id,
                data=dict(
                    group=vrrp_group_identity,
                    interface_type="dcim.interface",
                    interface_id=item.interface_id,
                    priority=item.priority,
                ),
            )

        # Index VIPs by host address and share reservation state across lookups.
        ips, candidates = {}, {}
        for ip in {ip.id: ip for ip in [*matching_ips, *owned_ips]}.values():
            vrrp_vip_identity = str(ipaddress.ip_interface(str(ip.address)).ip)
            owner = (
                f"group:{ip.assigned_object_id}"
                if ip.assigned_object_type == "ipam.fhrpgroup"
                else ip.assigned_object_id
            )
            ip_data = dict(
                id=ip.id,
                vrf=ip.vrf.name if ip.vrf else None,
                reserved=False,
                data=dict(
                    address=str(ip.address),
                    role=ip.role.value if ip.role else None,
                    assigned_object_type=ip.assigned_object_type,
                    assigned_object_id=owner,
                ),
            )
            ips.setdefault(vrrp_vip_identity, []).append(ip_data)
            if owner in groups:
                group = groups[owner]
                group["vips"][vrrp_vip_identity] = ip_data
                if ip_data["vrf"] is not None:
                    group["vrfs"].add(ip_data["vrf"])
                fields = group["data"]
                candidates.setdefault(
                    (fields["protocol"], fields["group_id"], vrrp_vip_identity), set()
                ).add(owner)
        for matches in ips.values():
            matches.sort(
                key=lambda ip: (ip["data"]["role"] not in ("vip", "vrrp"), ip["id"])
            )

        # Infer routing context from all member interfaces when VIP VRFs are absent.
        for group in groups.values():
            group["infer_vrf"] = not group["vrfs"]
        external_ids = set()
        for item in memberships:
            group = groups[f"group:{item.group.id}"]
            if (
                item.interface_type != "dcim.interface"
                or item.interface_id not in interfaces
            ):
                group["shared"] = True
                if item.interface_type == "dcim.interface" and group["infer_vrf"]:
                    external_ids.add(item.interface_id)
        if external_ids:
            interfaces.update(
                {
                    interface.id: interface
                    for interface in self.bulk_filter(
                        nb.dcim.interfaces,
                        id=sorted(external_ids),
                        fields="id,name,device,vrf",
                    )
                }
            )
        for item in memberships:
            group = groups[f"group:{item.group.id}"]
            if item.interface_type == "dcim.interface" and group["infer_vrf"]:
                interface = interfaces[item.interface_id]
                group["vrfs"].add(interface.vrf.name if interface.vrf else None)
        vrf_names = sorted(
            {data["vrf"] for data in live.values() if data["vrf"] is not None}
        )
        existing_vrfs = (
            {
                vrf.name
                for vrf in self.bulk_filter(nb.ipam.vrfs, name=vrf_names, fields="name")
            }
            if vip_use_vrf and vrf_names
            else set()
        )
        group_live = {}
        live_state = {device: {} for device in assignments}
        netbox_state = {device: {} for device in assignments}
        record_ids = {}
        new_vips = {}

        # Resolve each peer set by existing memberships and matching VIPs in its VRF.
        for vrrp_peer_identity, members in peers.items():
            protocol, group_id, vrrp_vip_identity, vrf = vrrp_peer_identity
            desired = live[members[0]]
            anchors = {
                assignments[device][vrrp_interface_identity]["data"]["group"]
                for device, vrrp_interface_identity in members
                if vrrp_interface_identity in assignments[device]
            }
            possible = candidates.get((protocol, group_id, vrrp_vip_identity), set())
            mixed = {
                identity for identity in possible if len(groups[identity]["vrfs"]) > 1
            }
            matches = {
                identity for identity in possible if groups[identity]["vrfs"] == {vrf}
            }
            found = anchors | matches
            if len(found) > 1 or mixed:
                ret.errors.append(
                    f"ambiguous NetBox VRRP groups for {members!r}; "
                    f"matching group IDs {sorted(groups[identity]['id'] for identity in found)}, "
                    f"groups with mixed interface VRFs {sorted(groups[identity]['id'] for identity in mixed)}"
                )
                ret.failed = True
                return ret
            vrrp_group_identity = next(
                iter(found), f"new:{members[0][0]}:{members[0][1]}"
            )
            group = groups.get(vrrp_group_identity)
            if group is not None and group["vrfs"] != {vrf}:
                ret.errors.append(
                    f"existing VRRP assignment '{members[0][0]}:{members[0][1]}' "
                    f"has NetBox group interface/VIP VRFs {group['vrfs']!r}, different from live VRF {vrf!r}"
                )
                continue
            if any(
                live[member]["authentication_type"] != desired["authentication_type"]
                for member in members
            ):
                ret.errors.append(
                    f"inconsistent live VRRP authentication for {members!r}"
                )
                ret.failed = True
                return ret
            ip_record = group["vips"].get(vrrp_vip_identity) if group else None
            conflict = None
            # Keep the target group's own VIP; only search when it needs one.
            if ip_record is None:
                for ip in ips.get(vrrp_vip_identity, []):
                    # Another planned group has already claimed this record.
                    if ip["reserved"]:
                        continue
                    owner = ip["data"]["assigned_object_id"]
                    # Reuse eligible unassigned IPs before checking roles. Their
                    # current role does not prevent assigning them to this group.
                    if owner is None:
                        # Global records are reusable; named VRFs must match.
                        if ip["vrf"] is None or ip["vrf"] == vrf:
                            ip_record = ip
                            break
                        continue
                    # A group in another routing context keeps its own VIP;
                    # this group needs a separate record for the same address.
                    if (
                        owner in groups
                        and len(groups[owner]["vrfs"]) == 1
                        and groups[owner]["vrfs"] != {vrf}
                    ):
                        continue
                    # Skip anycast, VIP, or other redundancy IPs already assigned
                    # to a different interface or group.
                    if (
                        owner is not None
                        and ip["data"]["role"] in IP_ROLES_ALLOW_DUPLICATES
                    ):
                        continue
                    conflict = ip
                # Do not take an ordinary assigned IP from another object.
                if ip_record is None and conflict is not None:
                    owner = conflict["data"]["assigned_object_id"]
                    if conflict["data"]["assigned_object_type"] == "ipam.fhrpgroup":
                        owner = owner.removeprefix("group:")
                    ret.errors.append(
                        f"matching NetBox IP '{conflict['data']['address']}' is already assigned to "
                        f"{conflict['data']['assigned_object_type']} {owner}; "
                        f"cannot use it for VRRP assignment '{members[0][0]}:{members[0][1]}'"
                    )
                    continue
            if (
                ip_record is None
                and vip_use_vrf
                and vrf is not None
                and vrf not in existing_vrfs
            ):
                ret.errors.append(
                    f"vrf '{vrf}' not found in NetBox; cannot create VIP for "
                    f"VRRP assignment '{members[0][0]}:{members[0][1]}'"
                )
                continue
            try:
                name = (
                    group["data"]["name"]
                    if group is not None and group["shared"]
                    else template.render(
                        device=nb_devices[members[0][0]],
                        interface=desired["interface"],
                        protocol=protocol,
                        group_id=group_id,
                        virtual_address=vrrp_vip_identity,
                    ).strip()
                )
                if (group is None or not group["shared"]) and (
                    not name or len(name) > 100
                ):
                    raise ValueError("group name must contain 1 to 100 characters")
            except (TemplateError, ValueError) as exc:
                ret.errors.append(f"failed to render VRRP group name: {exc}")
                ret.failed = True
                return ret
            fields = dict(
                protocol=protocol,
                group_id=group_id,
                name=name,
                auth_type=desired["authentication_type"],
            )
            if (
                vrrp_group_identity in group_live
                and group_live[vrrp_group_identity] != fields
            ):
                ret.errors.append(
                    f"inconsistent live VRRP state for group '{vrrp_group_identity}'"
                )
                ret.failed = True
                return ret
            group_live[vrrp_group_identity] = fields
            if group is None:
                group = groups[vrrp_group_identity] = dict(
                    id=None, data={}, vrfs={vrf}, shared=False, vips={}
                )
            vip = dict(
                address=vrrp_vip_identity,
                role="vrrp",
                assigned_object_type="ipam.fhrpgroup",
                assigned_object_id=vrrp_group_identity,
            )
            if ip_record is None:
                new_vips.setdefault(ipaddress.ip_address(vrrp_vip_identity), []).append(
                    vip
                )
                vip["status"] = "active"
                if vip_use_vrf:
                    vip["vrf"] = {"name": vrf} if vrf is not None else None
            else:
                ip_record["reserved"] = True
                vip["address"] = ip_record["data"]["address"]
                group["vips"][vrrp_vip_identity] = ip_record
            group_key = f"group/{vrrp_group_identity}"
            vip_key = f"vip/{vrrp_group_identity}/{vrrp_vip_identity}"
            record_ids[group_key] = group["id"]
            if ip_record is not None:
                record_ids[vip_key] = ip_record["id"]
            # Add the resolved group, VIP, and assignment to each peer's snapshot.
            for device, vrrp_interface_identity in members:
                data = live[(device, vrrp_interface_identity)]
                assignment_key = f"assignment/{vrrp_interface_identity}"
                live_state[device][group_key] = {
                    **fields,
                    "auth_type": data["authentication_type"],
                }
                live_state[device][vip_key] = vip
                live_state[device][assignment_key] = dict(
                    group=vrrp_group_identity,
                    interface_type="dcim.interface",
                    interface_id=data["interface_id"],
                    priority=data["priority"],
                )
                if group["id"] is not None:
                    netbox_state[device][group_key] = group["data"]
                if ip_record is not None:
                    netbox_state[device][vip_key] = ip_record["data"]

        # Report NetBox-only records as deletion candidates for fully observed devices.
        incomplete = set(ret.resources_failed)
        for device, records in assignments.items():
            for identity, record in records.items():
                assignment_key = f"assignment/{identity}"
                if device not in incomplete or assignment_key in live_state[device]:
                    netbox_state[device][assignment_key] = record["data"]
                    group_ref = record["data"]["group"]
                    group = groups[group_ref]
                    netbox_state[device][f"group/{group_ref}"] = group["data"]
                    for address, ip in group["vips"].items():
                        if ip["data"]["assigned_object_id"] == group_ref:
                            netbox_state[device][f"vip/{group_ref}/{address}"] = ip[
                                "data"
                            ]
                    record_ids[(device, assignment_key)] = record["id"]

        # Resolve masks once per new address and share them across VRF groups.
        if new_vips:
            ancestors = {
                str(ipaddress.ip_network(f"{host}/{length}", strict=False))
                for host in new_vips
                for length in range(host.max_prefixlen + 1)
            }
            networks = [
                ipaddress.ip_network(str(prefix.prefix), strict=False)
                for prefix in self.bulk_filter(
                    nb.ipam.prefixes, prefix=sorted(ancestors), fields="id,prefix"
                )
            ]
            for host, vips in new_vips.items():
                length = max(
                    (network.prefixlen for network in networks if host in network),
                    default=host.max_prefixlen,
                )
                for vip in vips:
                    vip["address"] = f"{host}/{length}"

        diff = self.make_diff(live_state, netbox_state)
        for device, actions in diff.items():
            ret.diff[device] = {
                "create": sorted(actions["create"]),
                "update": dict(sorted(actions["update"].items())),
                "delete": sorted(actions["delete"]),
                "in_sync": sorted(actions["in_sync"]),
            }
        if dry_run:
            ret.result = ret.diff
            return ret
        ret.result = {
            device: {
                "created": [],
                "updated": [],
                "deleted": [],
                "in_sync": actions["in_sync"],
            }
            for device, actions in diff.items()
        }
        if not any(actions["create"] or actions["update"] for actions in diff.values()):
            job.event("no VRRP changes required; deletion candidates are retained")
            return ret
        if with_approval and not review_sync_task_result(job, "VRRP sync", ret.diff):
            ret.status = "skipped"
            ret.dry_run = True
            ret.result = ret.diff
            ret.messages.append("review declined; changes were not applied")
            return ret

        # Deduplicate shared group and VIP writes while keeping assignments device-scoped.
        creates = {"group": {}, "vip": {}, "assignment": {}}
        updates = {"group": {}, "vip": {}, "assignment": {}}
        for device, actions in diff.items():
            for key in actions["create"]:
                kind = key.partition("/")[0]
                write_key = (device, key) if kind == "assignment" else key
                creates[kind][write_key] = dict(live_state[device][key])
            for key, changes in actions["update"].items():
                kind = key.partition("/")[0]
                write_key = (device, key) if kind == "assignment" else key
                updates[kind][write_key] = {
                    "id": record_ids[write_key],
                    **{field: change["new_value"] for field, change in changes.items()},
                }

        job.event("applying VRRP group changes")
        if creates["group"]:
            matching_fields = ("protocol", "group_id", "name")
            pending = {}
            for key, fields in creates["group"].items():
                identity = tuple(fields[field] for field in matching_fields)
                pending.setdefault(identity, []).append(key)

            # Split identical matching fields across batches to resolve IDs unambiguously.
            while pending:
                batch = {identity: keys.pop() for identity, keys in pending.items()}
                created = nb.ipam.fhrp_groups.create(
                    [creates["group"][key] for key in batch.values()]
                )
                created_ids = {
                    tuple(
                        getattr(record, field) for field in matching_fields
                    ): record.id
                    for record in created
                }
                if len(created) != len(batch) or created_ids.keys() != batch.keys():
                    message = (
                        "could not match created VRRP groups to the requested groups"
                    )
                    ret.errors.append(message)
                    ret.failed = True
                    job.event(message, severity="ERROR")
                    return ret
                for identity, key in batch.items():
                    groups[key.removeprefix("group/")]["id"] = created_ids[identity]
                pending = {identity: keys for identity, keys in pending.items() if keys}
        if updates["group"]:
            nb.ipam.fhrp_groups.update(list(updates["group"].values()))

        # Resolve group references to NetBox IDs before writing VIPs and assignments.
        job.event("applying VRRP VIP and interface assignment changes")
        for kind, endpoint, relation in (
            ("vip", nb.ipam.ip_addresses, "assigned_object_id"),
            ("assignment", nb.ipam.fhrp_group_assignments, "group"),
        ):
            new_records = list(creates[kind].values())
            changed_records = list(updates[kind].values())
            for fields in [*new_records, *changed_records]:
                if relation in fields:
                    fields[relation] = groups[fields[relation]]["id"]
            # Normalize existing VIP roles before submitting new duplicates.
            if changed_records and kind == "vip":
                endpoint.update(changed_records)
            if new_records:
                endpoint.create(new_records)
            if changed_records and kind == "assignment":
                endpoint.update(changed_records)

        for device, actions in diff.items():
            ret.result[device]["created"] = list(actions["create"])
            ret.result[device]["updated"] = list(actions["update"])
        job.event("vrrp sync complete; deletion candidates are retained")
        return ret
