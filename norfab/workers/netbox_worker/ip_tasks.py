import copy
import fnmatch
import ipaddress
import logging
from collections import Counter
from itertools import islice
from typing import Any, Union

import yaml
from pydantic import TypeAdapter

from norfab.core.worker import Job, Task
from norfab.models import Result

from .netbox_exceptions import NetboxAllocationError
from .netbox_models import (
    CreateIpBulkInput,
    CreateIpBulkResult,
    CreateIpInput,
    CreateIpResult,
    InterfaceMapRule,
    MoveIpInput,
    MoveIpResult,
    NetboxFastApiArgs,
    SyncActionSummary,
    SyncActionSummaryMap,
    SyncDeviceIpInput,
    SyncDeviceIpResult,
    SyncDevicePrefixesInput,
    SyncDevicePrefixesResult,
)
from .netbox_worker_utilities import (
    map_interface_name,
    merge_array_values,
    merge_resolved_custom_fields,
    resolve_vrf,
    review_sync_task_result,
    sync_diff_has_changes,
)

log = logging.getLogger(__name__)

DEFAULT_IGNORE_RANGES = [
    "127.0.0.0/8",
    "224.0.0.0/24",
    "fe80::/10",
    "ff02::/16",
    "::ffff:0:0/96",
    "::1/128",
]


def resolve_ip_role(
    ip: str, intf_name: Union[None, str], anycast_nets: list
) -> Union[None, str]:
    # check if IP is part of anycast ranges
    if anycast_nets:
        ip_addr = ipaddress.ip_interface(str(ip)).ip
        if any(ip_addr in net for net in anycast_nets):
            return "anycast"

    # check if interface is a loopback
    if intf_name and intf_name.lower().startswith(("loopback", "lo")):
        return "loopback"

    return None


def _ip_payload(ip_data: dict, ignore_vrf: bool) -> dict:
    payload = dict(ip_data)
    if ignore_vrf:
        payload.pop("vrf", None)
    return payload


def collect_live_interface_ip_data(
    client: Any,
    job: Job,
    ret: Result,
    devices: list,
    timeout: int,
    interface_map: Union[None, list] = None,
    device_types: Union[None, dict] = None,
    filter_by_name: Union[None, str] = None,
    filter_by_description: Union[None, str] = None,
) -> dict:
    """Collect interface IP data using the TTP interfaces getter."""
    job.event(f"retrieving live interfaces for {len(devices)} devices")
    parse_data = client.run_job(
        "nornir",
        "parse_ttp",
        kwargs={"get": "interfaces", "FL": devices},
        workers="all",
        timeout=timeout,
    )

    ret.resources_unsupported = sorted(
        {
            device
            for worker_data in parse_data.values()
            for device in worker_data["resources_unsupported"]
        }
    )
    normalised_live_all = {}
    for worker_name, worker_data in parse_data.items():
        ret.messages.extend(worker_data["messages"])
        worker_failures = worker_data["resources_failed"]
        ret.resources_failed.extend(worker_failures)
        reportable_failures = set(worker_failures).difference(ret.resources_unsupported)
        if worker_data["failed"]:
            msg = (
                f"{worker_name} - failed parse interfaces job for devices "
                f"{', '.join(sorted(reportable_failures)) or 'unknown'}"
            )
            ret.errors.append(msg)
            log.warning(msg)
            job.event(msg, severity="WARNING")
            continue
        if reportable_failures:
            msg = (
                f"{worker_name} failed to fetch interface data from devices "
                f"{', '.join(sorted(reportable_failures))}"
            )
            job.event(msg, severity="ERROR")
            log.error(msg)
            ret.errors.append(msg)
        for device_name, host_interfaces in worker_data["result"].items():
            if device_name in ret.resources_unsupported:
                continue
            filtered = {}
            for interface in host_interfaces:
                interface_name = map_interface_name(
                    interface["name"],
                    interface_map or [],
                    device_name,
                    (device_types or {}).get(device_name, ""),
                )
                interface_description = interface.get("description") or ""
                if filter_by_name and not fnmatch.fnmatch(
                    interface_name, filter_by_name
                ):
                    continue
                if filter_by_description and not fnmatch.fnmatch(
                    interface_description, filter_by_description
                ):
                    continue

                if not (
                    interface.get("ipv4_addresses") or interface.get("ipv6_addresses")
                ):
                    continue
                filtered[interface_name] = interface
            normalised_live_all[device_name] = filtered

    ret.resources_failed = sorted(set(ret.resources_failed))
    live_interface_count = sum(len(v) for v in normalised_live_all.values())
    job.event(f"normalised IP data from {live_interface_count} live interface(s)")
    return normalised_live_all


class NetboxIpTasks:

    @Task(
        input=MoveIpInput,
        output=MoveIpResult,
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        mcp={
            "annotations": {
                "title": "Move IP Addresses",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def move_ip(
        self,
        job: Job,
        from_device: str,
        from_interface: str,
        device: str,
        interface: str,
        is_primary: bool = False,
        instance: Union[None, str] = None,
        dry_run: bool = False,
        branch: Union[None, str] = None,
    ) -> Result:
        """Move all IP addresses from one device interface to another.

        Addresses, VRFs, roles, and metadata remain unchanged; existing destination
        addresses are retained. Identical interfaces and empty sources return
        unchanged without modifying primary references.

        Source primary references pointing to moved IPs are cleared even when
        is_primary is False, including same-device moves. With is_primary=True,
        moved addresses replace destination primaries for the affected families.
        A sole address in a family is selected automatically. Multiple addresses
        use the moved source primary; without one, selection fails before writes.
        Other destination primaries are preserved.

        Writes clear source primaries, move IPs, then set destination primaries.
        These requests are separate; a later failure does not undo earlier writes.
        Dry runs return proposed changes without writing. Branch operations
        require the Netbox branching plugin.

        Args:
            job: Current worker job used to report progress.
            from_device: Source Netbox device name; must identify one device.
            from_interface: Source interface name on that device.
            device: Destination Netbox device name; must identify one device.
            interface: Destination interface name on that device.
            is_primary: Set destination primaries to moved addresses, overriding
                existing primaries for the moved address families. Defaults to False.
            instance: Netbox instance name; defaults to the worker default.
            dry_run: Return proposed moves and primary changes without writes.
            branch: Branch to use; requires the Netbox branching plugin.

        Returns:
            Result: Source/destination, IP IDs and addresses, and primary updates.
                Status is updated for a move or unchanged for an empty source or
                identical interfaces. Dry runs include the proposed updates.

        Raises:
            ValueError: A device/interface is missing or primary selection is
                ambiguous. Non-unique lookups and Netbox API errors propagate.
        """
        instance = instance or self.default_instance
        nb = self._get_pynetbox(instance, branch=branch, job=job)
        # Resolve both ends before changing assignments or primary references.
        source = nb.dcim.devices.get(name=from_device)
        if source is None:
            raise ValueError(f"source device '{from_device}' not found")
        target = source if from_device == device else nb.dcim.devices.get(name=device)
        if target is None:
            raise ValueError(f"destination device '{device}' not found")
        source_interface = nb.dcim.interfaces.get(
            device_id=source.id, name=from_interface
        )
        target_interface = nb.dcim.interfaces.get(device_id=target.id, name=interface)
        if source_interface is None or target_interface is None:
            raise ValueError("source or destination interface not found")
        ret = Result(
            task=f"{self.name}:move_ip",
            resources=[instance],
            status="unchanged",
            dry_run=dry_run,
            result={
                "from_device": from_device,
                "from_interface": from_interface,
                "device": device,
                "interface": interface,
                "ip_addresses": [],
                "source_primary_updates": {},
                "destination_primary_updates": {},
            },
        )
        if source_interface.id == target_interface.id:
            return ret
        addresses = list(nb.ipam.ip_addresses.filter(interface_id=source_interface.id))
        if not addresses:
            return ret
        # Update only assignment fields so IP records and metadata are preserved.
        updates = []
        candidates = {4: [], 6: []}
        for address in addresses:
            candidates[ipaddress.ip_interface(address.address).version].append(
                address.id
            )
            updates.append(
                {
                    "id": address.id,
                    "assigned_object_type": "dcim.interface",
                    "assigned_object_id": target_interface.id,
                }
            )
            ret.result["ip_addresses"].append(
                {"id": address.id, "address": address.address}
            )
        # Choose all primaries before any writes; ambiguous choices must not move IPs.
        source_updates = {}
        target_updates = {}
        for family in (4, 6):
            field = f"primary_ip{family}"
            primary = getattr(source, field)
            primary_is_moving = primary is not None and primary.id in candidates[family]
            if primary_is_moving:
                source_updates[field] = None
            if not is_primary or not candidates[family]:
                continue
            if primary_is_moving:
                target_updates[field] = primary.id
            elif len(candidates[family]) == 1:
                target_updates[field] = candidates[family][0]
            else:
                raise ValueError(
                    f"cannot select IPv{family} primary from multiple moved addresses"
                )
        ret.result["source_primary_updates"] = source_updates
        ret.result["destination_primary_updates"] = target_updates
        job.event(
            f"moving {len(addresses)} IP addresses from '{from_device}:{from_interface}' to '{device}:{interface}', dry_run={dry_run}"
        )
        if not dry_run:
            # Clear source primaries before their IPs belong to another device.
            if source_updates:
                source.update(source_updates)
            nb.ipam.ip_addresses.update(updates)
            if target_updates:
                target.update(target_updates)
        ret.status = "updated"
        return ret

    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=CreateIpInput,
        output=CreateIpResult,
        mcp={
            "annotations": {
                "title": "Create IP Address",
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": False,
                "openWorldHint": True,
            }
        },
    )
    def create_ip(
        self,
        job: Job,
        prefix: Union[str, dict],
        device: Union[None, str] = None,
        interface: Union[None, str] = None,
        description: Union[None, str] = None,
        vrf: Union[None, str] = None,
        tags: Union[None, list] = None,
        dns_name: Union[None, str] = None,
        tenant: Union[None, str] = None,
        comments: Union[None, str] = None,
        role: Union[None, str] = None,
        status: Union[None, str] = None,
        is_primary: Union[None, bool] = None,
        instance: Union[None, str] = None,
        dry_run: Union[None, bool] = False,
        branch: Union[None, str] = None,
        mask_len: Union[None, int] = None,
        ip_index: Union[None, int] = None,
        create_peer_ip: Union[None, bool] = True,
        custom_fields: Union[None, dict] = None,
        vrrp_group: Union[None, str] = None,
    ) -> Result:
        """
        Allocate the next available or indexed usable IP address from a subnet.

        .. warning::

            **Dry-run limitation**: when ``dry_run=True``, ``mask_len`` is ignored and
            the candidate IP address is allocated directly from the parent prefix using
            the parent prefix mask length — no child subnet is created.

        This task finds or creates an IP address in NetBox, updates its metadata,
        optionally links it to a device/interface, and supports a dry run mode for
        previewing changes. Existing group or interface assignments are reused
        before allocating. For direct prefix allocations, interface reuse matches
        the address selected by ``ip_index`` when supplied. Child-subnet reuse
        with a different ``mask_len`` retains assignment-first behavior. An indexed
        address already in NetBox can be duplicated for anycast or VIP roles.

        Args:
            prefix (str): The prefix from which to allocate the IP address, could be:

                - IPv4 prefix string e.g. 10.0.0.0/24
                - IPv6 prefix string e.g. 2001::/64
                - Prefix description string to filter by
                - Dictionary with prefix filters to feed `pynetbox` filter method
                    e.g. `{"prefix": "10.0.0.0/24", "site": "foo", "role": "bar"}`,
                    `site` accepts a site name and `role` accepts a role name
                    resolved to `role_id`. An unknown role name raises
                    `NetboxAllocationError`.

            custom_fields (dict, optional): Custom-field names and values to PATCH
                on the allocated IP. Object and multiobject fields accept related
                object names or IDs. List values add to existing values; scalar
                values and null replace them. Definitions must exist in NetBox.
            description (str, optional): A description for the allocated IP address.
                For device/interface reuse, prefers an exact description match;
                otherwise reuses the sole address within the selected prefix and
                updates its description. Multiple remaining candidates raise
                NetboxAllocationError instead of allocating another address.
            device (str, optional): The device associated with the IP address.
            interface (str, optional): The interface associated with the IP address.
            is_primary (bool, optional): If True, set the allocated IPv4 or IPv6
                address as the device's primary IP, including when already assigned.
            vrrp_group (str, optional): Existing VRRP group name to assign the IP to.
                Must uniquely identify a VRRPv2 or VRRPv3 group. Reuses an IP assigned
                to that group within the selected prefix, optionally matching description.
                Cannot accompany device, interface, or is_primary=True. Disables peer
                allocation and defaults role to vrrp. Missing or ambiguous groups raise
                NetboxAllocationError before allocation. Returned when supplied.
            vrf (str, optional): Existing VRF name. Defaults to the global table
                when omitted, regardless of the destination interface's VRF.
                Existing IP lookups are scoped to this VRF. A supplied name must
                resolve before allocation.
            tags (list, optional): Tags to add without removing existing tags or
                duplicating tags already assigned.
            dns_name (str, optional): The DNS name for the IP address.
            tenant (str, optional): The tenant associated with the IP address.
            comments (str, optional): Additional comments for the IP address.
            status (str, optional): Status for the IP address, such as active,
                reserved, or deprecated. Updates an existing IP when different.
            instance (str, optional): The NetBox instance to use.
            dry_run (bool, optional): If True, do not actually allocate the IP address.
            branch (str, optional): Branch name to use, need to have branching plugin
                installed, automatically creates branch if it does not exist in Netbox.
            mask_len (int, optional): mask length to use for IP address on creation or to
                update existing IP address. On new IP address creation will create child
                subnet of `mask_len` within parent `prefix`, new subnet not created for
                existing IP addresses. Ignored when ``dry_run=True``.
            ip_index (int, optional): One-based position among usable IPs in the
                selected subnet. On a /31 or /127, both addresses are usable.
                Direct prefix allocations reuse only the selected interface IP.
                Existing child-subnet assignments are reused before indexing when
                ``mask_len`` differs from the parent prefix length.
                Out-of-range positions raise ``NetboxAllocationError``. When
                ``mask_len`` creates a child subnet, dry runs use the parent
                subnet because they do not create child subnets.
            create_peer_ip (bool, optional): If True creates IP address for link peer -
                remote device interface connected to requested device and interface.
                Disabled for IPv4 /32 and IPv6 /128 allocations, which have no
                room for a peer. Host allocations also skip peer-subnet reuse.
                Peer allocation errors are returned while the local IP remains allocated.

        Returns:
            Result: Allocation details. If no child subnet can be selected, the
                result is marked failed and includes any subnet probe errors.

        Raises:
            NetboxAllocationError: The requested VRF or destination interface does
                not exist, or an address cannot be selected or allocated.

        Tasks execution follow these steps:

        1. Tries to find an existing IP in NetBox within the selected prefix.
            For device/interface assignments, prefers a matching description or
            reuses the sole candidate, including anycast and VIP addresses.
            Ambiguous candidates fail; no candidates proceeds to allocation.

        2. If prefix is a string, determines if it's an IP network or a description.
            Builds a filter dictionary for NetBox queries, optionally including VRF.

        3. Queries NetBox for the prefix using the constructed filter.

        4. If dry_run is True, fetches the next available IP but doesn't create it.

        5. If not a dry run, creates the next available IP in the prefix.

        6. Updates IP attributes (description, tenant, DNS name, comments, role, tags)
            if provided and different from current values. Handles interface assignment and
            can set the IP as primary for the device.

        7. If changes were made and not a dry run, saves the IP and device updates to NetBox.
        """
        instance = instance or self.default_instance
        log.info(
            f"{self.name} - Create IP: Allocating IP from '{prefix}' for '{device}:{interface}' in '{instance}' Netbox"
        )
        ret = Result(task=f"{self.name}:create_ip", result={}, resources=[instance])
        tags = tags or []
        has_changes = False
        nb_ip = None
        nb_device = None
        create_peer_ip_data = {}
        nb = self._get_pynetbox(instance, branch=branch, job=job)
        job.event(
            f"creating IP address in '{instance}' for "
            f"'{device}:{interface}' from prefix '{prefix}', dry_run={dry_run}"
        )

        # Resolve the destination before allocating an IP or child prefix.
        nb_interface = None
        if device and interface:
            nb_interface = nb.dcim.interfaces.get(device=device, name=interface)
            if not nb_interface:
                raise NetboxAllocationError(
                    f"Unable to source '{device}:{interface}' interface from Netbox"
                )
        # Only an explicit VRF changes the global-table default.
        vrf_id = None
        if vrf:
            nb_vrf = nb.ipam.vrfs.get(name=vrf)
            if not nb_vrf:
                raise NetboxAllocationError(f"Unable to source VRF '{vrf}' from Netbox")
            vrf_id = nb_vrf.id

        nb_vrrp_group = None
        if vrrp_group is not None:
            try:
                nb_vrrp_group = nb.ipam.fhrp_groups.get(name=vrrp_group)
                if not nb_vrrp_group or nb_vrrp_group.protocol not in (
                    "vrrp2",
                    "vrrp3",
                ):
                    raise ValueError("expected an existing VRRPv2 or VRRPv3 group")
            except Exception as exc:
                raise NetboxAllocationError(
                    f"Unable to resolve VRRP group '{vrrp_group}': {exc}"
                ) from exc
            create_peer_ip = False
            role = role or "vrrp"

        # source parent prefix from Netbox
        if isinstance(prefix, str):
            # try converting prefix to network, if fails prefix is not an IP network
            try:
                _ = ipaddress.ip_network(prefix)
                is_network = True
            except Exception:
                is_network = False
            prefix = {"prefix" if is_network else "description": prefix}
        elif isinstance(prefix, dict):
            prefix = dict(prefix)
            prefix_site = prefix.pop("site", None)
            if prefix_site:
                nb_site = nb.dcim.sites.get(name=prefix_site)
                if not nb_site:
                    raise NetboxAllocationError(
                        f"Failed to get parent prefix site '{prefix_site}' from NetBox"
                    )
                prefix.update(scope_type="dcim.site", scope_id=nb_site.id)
            # NetBox's prefix filter accepts role slugs or role_id, not role names.
            # Resolve the task's role-name input to an ID before filtering prefixes.
            prefix_role = prefix.pop("role", None)
            if prefix_role is not None:
                nb_role = nb.ipam.roles.get(name=prefix_role)
                if not nb_role:
                    raise NetboxAllocationError(
                        f"Failed to get parent prefix role '{prefix_role}' from NetBox"
                    )
                prefix["role_id"] = nb_role.id
        if vrf_id is not None:
            prefix["vrf_id"] = vrf_id
        nb_prefixes = self.bulk_filter(nb.ipam.prefixes, **prefix)
        if vrf_id is None:
            # Without a requested VRF, keep only global prefixes.
            nb_prefixes = [item for item in nb_prefixes if item.vrf is None]

        if not nb_prefixes:
            raise NetboxAllocationError(
                f"Unable to source parent prefix from Netbox - {prefix}"
            )
        # Omit unknown VRFs from queries and select global candidates locally.
        vrf_filters = {"vrf_id": vrf_id} if vrf_id is not None else {}
        for nb_prefix in nb_prefixes:
            filters = {"parent": str(nb_prefix), **vrf_filters}
            if nb_vrrp_group is not None:
                filters.update(
                    assigned_object_type="ipam.fhrpgroup",
                    assigned_object_id=nb_vrrp_group.id,
                )
                if description:
                    filters["description"] = description
            elif device and interface:
                filters.update(device=device, interface=interface)
            elif description:
                filters["description"] = description
            else:
                continue
            candidates = list(nb.ipam.ip_addresses.filter(**filters))
            if vrf_id is None:
                candidates = [ip for ip in candidates if ip.vrf is None]
            if device and interface:
                # Keep child-subnet reuse unchanged when mask_len allocates one.
                network = ipaddress.ip_network(str(nb_prefix))
                if ip_index is not None and mask_len in (None, network.prefixlen):
                    selected_ip = next(
                        islice(network.hosts(), ip_index - 1, ip_index), None
                    )
                    if selected_ip is None:
                        raise NetboxAllocationError(
                            f"ip_index {ip_index} exceeds the usable IPs in {network}"
                        )
                    candidates = [
                        ip
                        for ip in candidates
                        if ipaddress.ip_interface(ip.address).ip == selected_ip
                    ]
                if description:
                    matching = [
                        ip for ip in candidates if ip.description == description
                    ]
                    if matching:
                        candidates = matching
            if len(candidates) > 1:
                raise NetboxAllocationError(
                    f"Multiple IP addresses match within prefix '{nb_prefix}' "
                    f"in VRF '{vrf}' for '{device}:{interface}', description '{description}'"
                )
            nb_ip = candidates[0] if candidates else None
            if nb_ip:
                break
        # if no existing IP found, find parent prefix that has available subnets to allocate
        else:
            allocation_errors = []
            for nb_prefix in nb_prefixes:
                parent_prefix_len = int(str(nb_prefix).split("/")[1])
                if ip_index is not None:
                    break
                # check if can create child subnet in prefix
                elif mask_len and mask_len != parent_prefix_len:
                    try:
                        candidate = self.create_prefix(
                            job=job,
                            parent={"id": nb_prefix.id},
                            vrf=vrf,
                            prefixlen=mask_len,
                            instance=instance,
                            branch=branch,
                            dry_run=True,
                        )
                        if candidate.failed is False and candidate.result.get("prefix"):
                            break
                    except Exception as exc:
                        msg = f"error checking available /{mask_len} subnet in '{nb_prefix}' - {exc}"
                        log.error(msg)
                        allocation_errors.append(msg)
                        continue
                elif nb_prefix.available_ips.list():
                    break
            else:
                ret.errors.extend(allocation_errors)
                ret.errors.append(
                    f"No subnets of {mask_len} length or IPs available in parent prefix - {prefix}"
                )
                ret.failed = True
                return ret

        # create new IP address
        if not nb_ip:
            allocation_prefix = ipaddress.ip_network(str(nb_prefix))
            parent_prefix_len = allocation_prefix.prefixlen
            # A host prefix has only one address, regardless of peer settings.
            host_allocation = (
                mask_len if mask_len is not None else allocation_prefix.prefixlen
            ) == allocation_prefix.max_prefixlen
            if host_allocation:
                create_peer_ip = False
            # check if interface has link peer that has IP within parent prefix
            if device and interface and not host_allocation and ip_index is None:
                connection = self.get_connections(
                    job=job,
                    devices=[device],
                    interfaces=[interface],
                    instance=instance,
                    branch=branch,
                )
                if interface in connection.result[device]:
                    peer = connection.result[device][interface]
                    # do not process breakout cables
                    if isinstance(peer["remote_interface"], list):
                        peer["remote_interface"] = None
                    # try to source peer ip subnet
                    nb_peer_ip = None
                    if peer["remote_device"] and peer["remote_interface"]:
                        peer_ips = list(
                            nb.ipam.ip_addresses.filter(
                                device=peer["remote_device"],
                                interface=peer["remote_interface"],
                                parent=str(nb_prefix),
                                **vrf_filters,
                            )
                        )
                        if vrf_id is None:
                            peer_ips = [ip for ip in peer_ips if ip.vrf is None]
                        if len(peer_ips) > 1:
                            raise NetboxAllocationError(
                                f"Multiple peer IP addresses match within prefix '{nb_prefix}' in VRF '{vrf}'"
                            )
                        nb_peer_ip = peer_ips[0] if peer_ips else None
                    # try to source peer ip subnet
                    nb_peer_prefix = None
                    if nb_peer_ip:
                        peer_ip = ipaddress.ip_interface(nb_peer_ip.address)
                        peer_prefixes = list(
                            nb.ipam.prefixes.filter(
                                prefix=str(peer_ip.network), **vrf_filters
                            )
                        )
                        if vrf_id is None:
                            peer_prefixes = [
                                item for item in peer_prefixes if item.vrf is None
                            ]
                        if len(peer_prefixes) > 1:
                            raise NetboxAllocationError("multiple peer prefixes match")
                        nb_peer_prefix = peer_prefixes[0] if peer_prefixes else None
                    elif create_peer_ip and peer["remote_interface"]:
                        create_peer_ip_data = {
                            "device": peer["remote_device"],
                            "interface": peer["remote_interface"],
                            "vrf": vrf,
                            "branch": branch,
                            "tenant": tenant,
                            "dry_run": dry_run,
                            "tags": tags,
                            "status": status,
                            "create_peer_ip": False,
                            "instance": instance,
                            "mask_len": mask_len,
                        }
                    # use peer subnet to create IP address
                    if nb_peer_prefix:
                        nb_prefix = nb_peer_prefix
                        mask_len = None  # cancel subnet creation
                        job.event(
                            f"using link peer '{peer['remote_device']}:{peer['remote_interface']}' "
                            f"prefix '{nb_peer_prefix}' to create IP address"
                        )
            # if mask_len provided create new subnet
            if mask_len and not dry_run and mask_len != parent_prefix_len:
                if mask_len < parent_prefix_len:
                    raise ValueError(
                        f"Mask length '{mask_len}' must be longer then '{parent_prefix_len}' prefix length"
                    )
                prefix_status = status
                if prefix_status not in ["active", "reserved", "deprecated"]:
                    prefix_status = None
                # find next available subnet with available IPs
                while not job.is_timed_out():
                    child_subnet = self.create_prefix(
                        job=job,
                        parent={"id": nb_prefix.id},
                        prefixlen=mask_len,
                        vrf=vrf,
                        tags=tags,
                        tenant=tenant,
                        status=prefix_status,
                        instance=instance,
                        branch=branch,
                    )
                    if child_subnet.failed is True:
                        raise NetboxAllocationError(
                            f"Unable to create child subnet of mask length "
                            f"'{mask_len}' inside '{prefix}' parent prefix"
                        )

                    child_prefix = {
                        "prefix": child_subnet.result["prefix"],
                        **vrf_filters,
                    }
                    child_prefixes = list(nb.ipam.prefixes.filter(**child_prefix))
                    if vrf_id is None:
                        child_prefixes = [
                            item for item in child_prefixes if item.vrf is None
                        ]
                    if len(child_prefixes) > 1:
                        raise NetboxAllocationError(
                            "multiple allocated child prefixes match"
                        )
                    nb_child_prefix = child_prefixes[0] if child_prefixes else None

                    if not nb_child_prefix:
                        raise NetboxAllocationError(
                            f"Unable to source child prefix of mask length "
                            f"'{mask_len}' from '{child_prefix}' parent prefix"
                        )

                    # check how many IPs available in child prefix
                    available_ip_count = len(nb_child_prefix.available_ips.list())
                    if not available_ip_count:
                        msg = f"{nb_child_prefix} - created child prefix but it has no available IPs, continue"
                        log.info(msg)
                        job.event(msg)
                    elif create_peer_ip and available_ip_count < 2:
                        msg = f"{nb_child_prefix} - created child prefix but it has less than 2 available IPs, create peer ip is True, need two IPs, continue"
                        log.info(msg)
                        job.event(msg)
                    else:
                        nb_prefix = nb_child_prefix
                        break
                else:
                    raise NetboxAllocationError(
                        f"Unable to find a child subnet of mask length '{mask_len}' "
                        f"with sufficient available IPs inside '{nb_prefix}', vrf '{vrf}'"
                    )
            if ip_index is not None:
                network = ipaddress.ip_network(str(nb_prefix))
                # hosts() includes both /31 endpoints and excludes IPv4 broadcasts.
                selected_ip = next(
                    islice(network.hosts(), ip_index - 1, ip_index), None
                )
                if selected_ip is None:
                    raise NetboxAllocationError(
                        f"ip_index {ip_index} exceeds the usable IPs in {network}"
                    )
                address = f"{selected_ip}/{network.prefixlen}"
                existing_ip = None
                for ip in nb.ipam.ip_addresses.filter(address=address):
                    if getattr(ip.vrf, "name", None) == vrf:
                        existing_ip = ip
                        break
                if existing_ip and role not in ("anycast", "vip"):
                    raise NetboxAllocationError(
                        f"cannot create IP address {address}: it already exists"
                    )
                if dry_run:
                    preview_address = address
                else:
                    if (
                        existing_ip
                        and getattr(existing_ip.role, "value", existing_ip.role) != role
                    ):
                        # NetBox requires the existing record to have a shared role.
                        existing_ip.update({"role": role})
                    nb_ip = nb.ipam.ip_addresses.create(
                        address=address, role=role, vrf=vrf_id
                    )
            else:
                if dry_run:
                    preview_address = str(nb_prefix.available_ips.list()[0])
                else:
                    # Explicit None keeps new addresses in the global table.
                    nb_ip = nb_prefix.available_ips.create(vrf=vrf_id)

            if dry_run:
                ret.status = "unchanged"
                ret.dry_run = True
                ret.result = {
                    "address": preview_address,
                    "description": description,
                    "vrf": vrf,
                    "device": device,
                    "interface": interface,
                }
                if vrrp_group is not None:
                    ret.result["vrrp_group"] = vrrp_group
                # add branch to results
                if branch is not None:
                    ret.result["branch"] = branch
                job.event(f"dry-run: would create IP address '{preview_address}'")
                return ret
            job.event(
                f"created '{nb_ip}' IP address for '{device}:{interface}' within '{nb_prefix}' prefix"
            )
            ret.status = "created"
        else:
            job.event(f"using existing IP address {nb_ip}")
            ret.status = "updated"

        # update IP address parameters
        if nb_vrrp_group is not None and (
            nb_ip.assigned_object_type != "ipam.fhrpgroup"
            or nb_ip.assigned_object_id != nb_vrrp_group.id
        ):
            nb_ip.assigned_object_type = "ipam.fhrpgroup"
            nb_ip.assigned_object_id = nb_vrrp_group.id
            has_changes = True
        if custom_fields is not None:
            reference_fields = self.bulk_filter(
                nb.extras.custom_fields,
                object_type="ipam.ipaddress",
                type=["object", "multiobject"],
            )
            # The helper converts NetBox's reference objects to writeable IDs
            # and adds new list values without duplicating existing ones.
            current_fields, merged_fields = merge_resolved_custom_fields(
                self,
                nb,
                nb_ip,
                custom_fields,
                [field for field in reference_fields if field.type.value == "object"],
                [
                    field
                    for field in reference_fields
                    if field.type.value == "multiobject"
                ],
            )
            if merged_fields != current_fields:
                if not dry_run:
                    nb_ip.update({"custom_fields": merged_fields})
                has_changes = True
        if description and description != nb_ip.description:
            nb_ip.description = description
            has_changes = True
        if tenant and tenant != getattr(nb_ip.tenant, "name", None):
            nb_ip.tenant = {"name": tenant}
            has_changes = True
        if dns_name and dns_name != nb_ip.dns_name:
            nb_ip.dns_name = dns_name
            has_changes = True
        if comments and comments != nb_ip.comments:
            nb_ip.comments = comments
            has_changes = True
        if role and role != getattr(nb_ip.role, "value", nb_ip.role):
            nb_ip.role = role
            has_changes = True
        if status and status != getattr(nb_ip.status, "value", nb_ip.status):
            nb_ip.status = status
            has_changes = True
        if tags:
            current_tags = merge_array_values(nb_ip.tags, [], attribute="name")
            merged_tags = merge_array_values(nb_ip.tags, tags, attribute="name")
            if merged_tags != current_tags:
                nb_ip.tags = merged_tags
                has_changes = True
        if device and interface:
            if not nb_ip.assigned_object or (
                nb_ip.assigned_object.id != nb_interface.id
            ):
                nb_ip.assigned_object_id = nb_interface.id
                nb_ip.assigned_object_type = "dcim.interface"
                has_changes = True
                log.info(
                    f"{device}:{nb_interface} - association {nb_ip} IP address with interface"
                )
            if is_primary is True:
                device_record = nb.dcim.devices.get(name=device)
                # Select the primary field once for either address family.
                primary_field = (
                    "primary_ip4"
                    if ipaddress.ip_interface(str(nb_ip)).version == 4
                    else "primary_ip6"
                )
                primary_ip = getattr(device_record, primary_field)
                if not primary_ip or primary_ip.id != nb_ip.id:
                    setattr(device_record, primary_field, nb_ip.id)
                    nb_device = device_record
        if mask_len and not str(nb_ip).endswith(f"/{mask_len}"):
            address = str(nb_ip).split("/")[0]
            nb_ip.address = f"{address}/{mask_len}"
            has_changes = True

        # save IP address into Netbox
        if dry_run is True:
            ret.status = "unchanged"
            ret.dry_run = True
        elif has_changes or nb_device:
            if has_changes:
                nb_ip.save()
                job.event(f"updated '{str(nb_ip)}' IP address parameters")
            if nb_device:
                nb_device.save()
        elif ret.status != "created":
            ret.status = "unchanged"

        # form and return results
        ret.result = {
            "address": str(nb_ip),
            "description": str(nb_ip.description),
            "vrf": str(nb_ip.vrf) if not vrf else nb_ip.vrf["name"],
            "device": device,
            "interface": interface,
        }
        if vrrp_group is not None:
            ret.result["vrrp_group"] = vrrp_group
        # add branch to results
        if branch is not None:
            ret.result["branch"] = branch

        # create IP address for peer
        if create_peer_ip and create_peer_ip_data:
            job.event(
                f"creating IP address for link peer '{create_peer_ip_data['device']}:{create_peer_ip_data['interface']}'"
            )
            try:
                peer_ip = self.create_ip(
                    **create_peer_ip_data, prefix=str(nb_prefix), job=job
                )
            except Exception as exc:
                ret.errors.append(
                    f"failed to allocate link peer IP: {exc}; local IP '{nb_ip}' may already be allocated"
                )
            else:
                if peer_ip.failed:
                    ret.errors.append(
                        f"failed to allocate link peer IP; local IP '{nb_ip}' may already be allocated"
                    )
                    ret.errors.extend(peer_ip.errors)
                else:
                    ret.result["peer"] = peer_ip.result

        job.event(f"IP address task complete for '{str(nb_ip)}'")
        return ret

    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=CreateIpBulkInput,
        output=CreateIpBulkResult,
        mcp={
            "annotations": {
                "title": "Create IP Addresses Bulk",
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": False,
                "openWorldHint": True,
            }
        },
    )
    def create_ip_bulk(
        self,
        job: Job,
        prefix: Union[str, dict],
        devices: list[str] = None,
        interface_list: list[str] = None,
        interface_regex: str = None,
        instance: Union[None, str] = None,
        dry_run: Union[None, bool] = False,
        branch: Union[None, str] = None,
        description: Union[None, str] = None,
        vrf: Union[None, str] = None,
        tags: Union[None, list] = None,
        dns_name: Union[None, str] = None,
        tenant: Union[None, str] = None,
        comments: Union[None, str] = None,
        role: Union[None, str] = None,
        status: Union[None, str] = None,
        is_primary: Union[None, bool] = None,
        mask_len: Union[None, int] = None,
        create_peer_ip: Union[None, bool] = True,
    ) -> Result:
        """
        Bulk assigns IP addresses to interfaces of specified devices.

        .. warning::

            **Dry-run limitation**: when ``dry_run=True``, ``mask_len`` is ignored and
            the same candidate IP address (taken directly from the parent prefix using
            the parent prefix mask length) is returned for every interface — no child
            subnets are created.

        Args:
            job (Job): The job instance used for logging and tracking the task.
            prefix (Union[str, dict]): The prefix to allocate IPs from; IPv4/IPv6 network
                string, prefix description, or dict with pynetbox filter keys.
            devices (list[str], optional): List of device names to assign IP addresses to.
            interface_list (list[str], optional): List of specific interface names to target.
                Takes precedence over `interface_regex` when both are provided.
            interface_regex (str, optional): Regex pattern to match interface names.
            instance (str, optional): The NetBox instance name to use.
            dry_run (bool, optional): If True, preview changes without committing to NetBox.
            branch (str, optional): NetBox branching plugin branch name to use.
            description (str, optional): Description for the allocated IP addresses.
            vrf (str, optional): VRF name for the IP addresses.
            tags (list, optional): List of tags to associate with the IP addresses.
            dns_name (str, optional): DNS name for the IP addresses.
            tenant (str, optional): Tenant name to associate with the IP addresses.
            comments (str, optional): Additional comments for the IP addresses.
            role (str, optional): Role for the IP addresses, e.g. 'loopback', 'anycast'.
            status (str, optional): Status for the IP addresses, e.g. 'active', 'reserved', 'deprecated'.
            is_primary (bool, optional): If True, set each IP as the primary IP for its device.
            mask_len (int, optional): Mask length for the IP addresses; creates a child subnet
                of this length within the parent prefix. Ignored when ``dry_run=True``.
            create_peer_ip (bool, optional): If True, creates an IP address for the link peer interface.

        Returns:
            Result: A Result object containing per-device, per-interface IP allocation results.
        """
        instance = instance or self.default_instance
        log.info(
            f"{self.name} - Create IP bulk: Assigning IPs for {len(devices or [])} device(s) from '{instance}' Netbox"
        )
        ret = Result(
            task=f"{self.name}:create_ip_bulk", result={}, resources=[instance]
        )
        job.event(
            f"creating IP addresses in bulk for {len(devices)} device(s), dry_run={dry_run}"
        )

        # get list of all interfaces
        interfaces = self.get_interfaces(
            job=job,
            devices=devices,
            interface_list=interface_list,
            interface_regex=interface_regex,
            instance=instance,
            branch=branch,
        )
        if interfaces.errors:
            job.event(
                "failed to retrieve interfaces for bulk IP creation", severity="ERROR"
            )
            ret.errors.extend(interfaces.errors)
            ret.failed = True
            return ret
        interface_count = sum(len(v) for v in interfaces.result.values())
        job.event(f"retrieved {interface_count} interface(s) for bulk IP creation")

        # iterate over interfaces and assign IP addresses
        job.event(f"processing {interface_count} interface(s) for bulk IP creation")
        for device, device_interfaces in interfaces.result.items():
            ret.result[device] = {}
            for interface in sorted(device_interfaces.keys()):
                create_ip = self.create_ip(
                    job=job,
                    device=device,
                    interface=interface,
                    instance=instance,
                    prefix=prefix,
                    dry_run=dry_run,
                    branch=branch,
                    description=description,
                    vrf=vrf,
                    tags=tags,
                    dns_name=dns_name,
                    tenant=tenant,
                    comments=comments,
                    role=role,
                    status=status,
                    is_primary=is_primary,
                    mask_len=mask_len,
                    create_peer_ip=create_peer_ip,
                )
                ret.result[device][interface] = create_ip.result

        if dry_run is True:
            ret.dry_run = True

        job.event("bulk IP address creation task complete")
        return ret

    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=SyncDeviceIpInput,
        output=SyncDeviceIpResult,
        mcp={
            "annotations": {
                "title": "Sync Device IP Addresses",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def sync_device_ip(
        self,
        job: Job,
        instance: Union[None, str] = None,
        dry_run: bool = False,
        with_approval: bool = False,
        timeout: int = 600,
        devices: Union[None, list] = None,
        branch: str = None,
        anycast_ranges: Union[None, list] = None,
        ignore_ranges: Union[None, str, list] = None,
        ignore_vrf: bool = True,
        interface_map: Union[None, str, list] = None,
        filter_by_name: Union[None, str] = None,
        filter_by_description: Union[None, str] = None,
        filter_by_prefix: Union[None, str] = None,
        filter_by_ip: Union[None, str] = None,
        batch_size: int = 1000,
        **kwargs: Any,
    ) -> Result:
        """
        Synchronize IP addresses from live devices into NetBox.

        The task follows a three-step pipeline:

        1. **Collect live state**: Run a Nornir ``parse_ttp`` get interfaces job against
           devices to collect live IP addresses per interface.
        2. **Fetch NetBox state**: Retrieve existing IP address objects from NetBox.
        3. **Reconcile**: Create new IP address objects, update existing unassigned or
           stale ones, and mark already-correct entries as in-sync.

        **Dry-run mode** (``dry_run=True``): returns the reconciliation plan without
        making any changes. Result is keyed by device name::

        ```
        {
            "<device>": {
                "created": ["10.0.0.1/31", ...],
                "updated": ["10.0.0.3/31", ...],
                "in_sync": ["10.0.0.5/31", ...]
            }
        }
        ```

        **Live-run mode** (``dry_run=False``, default): applies changes and returns
        the same structure showing what was done.

        **Side Effects**

        1. Parsed live anycast addresses extend the task's anycast ranges with
            IPv4 /32 or IPv6 /128 host networks, regardless of VRF. Overlapping
            NetBox IP records have their role updated to `anycast`.
        2. Parsed TTP IP roles are synchronized to NetBox, except for FHRP
            addresses using the `vrrp`, `glbp`, `hsrp`, or `carp` roles.
        3. Addresses with the `anycast` or `vip` role may be assigned to multiple
            interfaces, with a separate NetBox IP record for each interface.

        Args:
            job: NorFab Job object containing relevant metadata.
            instance (str, optional): The NetBox instance name to use.
            dry_run (bool, optional): If True, no changes will be made to NetBox.
            with_approval (bool, optional): Preview changes, ask for review, then apply them.
            timeout (int, optional): Timeout in seconds for the Nornir parse_ttp job.
            devices (list, optional): List of device names to sync.
            branch (str, optional): NetBox branch name to use.
            anycast_ranges (list, optional): IP prefix(es) used to classify
                IP addresses as anycast role, or an ``nf://`` or ``git://<remote>/`` YAML
                file containing a list of prefixes, e.g. ``'10.3.250.0/24'``.
            ignore_ranges (list, optional): Prefixes to ignore IP addresses for, includes
                by default 127.0.0.0/8, 224.0.0.0/24 and others
            ignore_vrf (bool, optional): If True, discovered interface VRFs are ignored
                for IP writes. Existing VRF-scoped IPs are still matched by address
                and their VRF is left unchanged. Defaults to True.
            interface_map: Ordered interface rename rules, or an ``nf://`` YAML
                file containing them. Mapping is applied before interface filtering
                and NetBox interface lookup. The first matching rule wins.
            filter_by_name (str, optional): Glob pattern to restrict which interfaces
                are included by name, e.g. ``'Loopback*'`` or ``'Eth*'``.
            filter_by_description (str, optional): Glob pattern to restrict which
                interfaces are included by description, e.g. ``'uplink*'``.
            filter_by_prefix (str, optional): IP prefix to restrict which IP addresses
                are included, e.g. ``'10.0.0.0/8'``. Skips IPs not within this prefix.
            filter_by_ip (str, optional): Glob pattern to restrict which IP addresses
                are included, e.g. ``'10.0.*'``.
            **kwargs: Additional Nornir host filter keyword arguments passed to
                ``parse_ttp`` (e.g. ``FL``, ``FC``, ``FB``).

        Returns:
            Result: Per-device action summary with ``created``, ``updated``, and
                ``in_sync`` IP address lists. ``Result.diff`` contains the
                corresponding ``create``, ``update``, ``delete``, and ``in_sync``
                reconciliation plan; ``delete`` is always empty because this task
                does not delete IP addresses. Devices without an interface
                parser are listed in ``resources_unsupported``.
        """
        devices = devices or []
        if self.is_url(interface_map):
            interface_map = TypeAdapter(list[InterfaceMapRule]).validate_python(
                yaml.safe_load(self.fetch_file(interface_map, raise_on_fail=True)) or []
            )
        interface_map = [
            rule.model_dump() if hasattr(rule, "model_dump") else dict(rule)
            for rule in interface_map or []
        ]
        instance = instance or self.default_instance
        ret = Result(
            task=f"{self.name}:sync_device_ip",
            result=SyncActionSummaryMap().model_dump(),
            resources=[instance],
            diff={},
            dry_run=dry_run,
        )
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
        log.info(
            f"{self.name} - Sync device IP: Processing {len(devices)} device(s) in '{instance}'"
        )

        # pre-process anycast ranges
        if self.is_url(anycast_ranges):
            anycast_ranges = yaml.safe_load(
                self.fetch_file(anycast_ranges, raise_on_fail=True)
            )
        if isinstance(anycast_ranges, str):
            anycast_ranges = [anycast_ranges]
        anycast_nets = [
            ipaddress.ip_network(str(pfx), strict=False) for pfx in anycast_ranges or []
        ]
        ignore_ranges = ignore_ranges or DEFAULT_IGNORE_RANGES
        if isinstance(ignore_ranges, str):
            ignore_ranges = [ignore_ranges]
        ignore_nets = [
            ipaddress.ip_network(str(prefix), strict=False) for prefix in ignore_ranges
        ]
        filter_prefix_net = (
            ipaddress.ip_network(filter_by_prefix, strict=False)
            if filter_by_prefix
            else None
        )

        job.event(f"syncing IP addresses for {len(devices)} devices, dry_run={dry_run}")

        # filter out devices not defined in NetBox
        job.event(f"validating {len(devices)} device(s) exist in NetBox")
        nb_devices_data = {
            d.name: {
                "id": d.id,
                "name": d.name,
                "device_type": d.device_type.model,
            }
            for d in self.bulk_filter(
                nb.dcim.devices,
                name=devices,
                fields="id,name,device_type",
            )
        }
        for d in list(devices):
            if d not in nb_devices_data:
                msg = f"{d} - device not found in Netbox"
                log.error(msg)
                job.event(msg, severity="ERROR")
                ret.errors.append(msg)
                devices.remove(d)
        if not devices:
            job.event(
                "no valid NetBox devices remain after validation", severity="ERROR"
            )
            ret.failed = True
            return ret
        job.event(f"validated {len(devices)} device(s) in NetBox")

        # gather and filter live interface data from Nornir parse_ttp
        normalised_live_all = collect_live_interface_ip_data(
            client=self.client,
            job=job,
            ret=ret,
            devices=devices,
            timeout=timeout,
            interface_map=interface_map,
            device_types={
                name: data["device_type"] for name, data in nb_devices_data.items()
            },
            filter_by_name=filter_by_name,
            filter_by_description=filter_by_description,
        )

        devices = [
            device for device in devices if device not in ret.resources_unsupported
        ]
        if not devices:
            ret.failed = bool(ret.errors)
            return ret

        # Fail the sync if no device returned parsed interface data.
        if not normalised_live_all:
            msg = "no live interface parsing results collected for IP sync"
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
            ret.failed = True
            return ret

        # Report devices missing from partial results unless already marked failed.
        for device in sorted(set(devices) - normalised_live_all.keys()):
            if device in ret.resources_failed:
                continue
            msg = f"{device} - no live interface data returned, skipping device"
            ret.errors.append(msg)
            ret.resources_failed.append(device)
            log.error(msg)
            job.event(msg, severity="ERROR")

        # Build diffs only for devices with a parsed result, including those with no IPs.
        devices = [device for device in devices if device in normalised_live_all]

        # fetch interfaces data from NetBox to resolve interface IDs
        job.event("fetching NetBox interfaces to resolve IP assignments")
        nb_interfaces_result = self.get_interfaces(
            job=job,
            instance=instance,
            branch=branch,
            devices=devices,
            ip_addresses=False,
            cache="refresh",
        )
        if nb_interfaces_result.errors:
            job.event("failed to fetch NetBox interfaces for IP sync", severity="ERROR")
            ret.errors.extend(nb_interfaces_result.errors)
            ret.failed = True
            return ret

        # per-device result tracking
        device_results = {
            device_name: SyncActionSummary().model_dump() for device_name in devices
        }
        ret.result = device_results
        ret.diff = {
            device_name: {
                "create": [],
                "update": {},
                "delete": [],
                "in_sync": [],
            }
            for device_name in devices
        }

        # collect all discovered IP addresses
        job.event("collecting live IP address candidates")
        all_ip_live = []
        for device_name in devices:
            interfaces = normalised_live_all[device_name]
            nb_raw = nb_interfaces_result.result.get(device_name, {})
            for intf_name, intf_data in interfaces.items():
                for ip_data in (intf_data.get("ipv4_addresses") or []) + (
                    intf_data.get("ipv6_addresses") or []
                ):
                    parsed_ip_role = ip_data.get("ip_address_role") or None
                    if parsed_ip_role in ("vrrp", "glbp", "hsrp", "carp"):
                        continue
                    # Normalize IPv6 spellings for NetBox matching
                    ip = ipaddress.ip_interface(str(ip_data["ip"]))
                    host_address = (
                        ip.ip
                    )  # Host address object without the prefix length.
                    ip = str(ip)
                    if filter_prefix_net and host_address not in filter_prefix_net:
                        continue
                    if filter_by_ip and not fnmatch.fnmatch(
                        str(host_address), filter_by_ip
                    ):
                        continue
                    if any(host_address in network for network in ignore_nets):
                        continue
                    if intf_name not in nb_raw:
                        msg = (
                            f"skipping IP {ip} for {device_name}:{intf_name}, "
                            "interface missing from NetBox, run interface sync first"
                        )
                        ret.messages.append(msg)
                        log.warning(msg)
                        job.event(msg, severity="WARNING")
                        continue
                    vrf = (
                        None
                        if ignore_vrf
                        else resolve_vrf(intf_data["vrf"], nb, job, ret, self.name)
                    )
                    resolved_ip_role = resolve_ip_role(ip, intf_name, anycast_nets)
                    # Preserve explicit roles parsed from the device, while anycast
                    # detection remains authoritative for configured anycast ranges.
                    if parsed_ip_role and resolved_ip_role != "anycast":
                        resolved_ip_role = parsed_ip_role
                    if resolved_ip_role == "anycast":
                        anycast_nets.append(
                            ipaddress.ip_network(
                                f"{host_address}/{host_address.max_prefixlen}"
                            )
                        )
                    ip_live = {
                        "device": device_name,
                        "interface": intf_name,
                        "address": ip,
                        "vrf": vrf,
                        "role": resolved_ip_role,
                        "assigned_object_type": "dcim.interface",
                        "assigned_object_id": nb_raw[intf_name]["id"],
                    }
                    all_ip_live.append(ip_live)

        if not all_ip_live:
            log.info("no eligible IP addresses to sync")
            job.event("no eligible IP addresses to sync")
            return ret
        job.event(f"collected {len(all_ip_live)} live IP address candidate(s)")

        # fetch existing IP addresses from NetBox
        job.event(f"fetching {len(all_ip_live)} matching IP address(es) from NetBox")
        nb_records = self.bulk_filter(
            endpoint=nb.ipam.ip_addresses,
            address=[ip["address"].split("/")[0] for ip in all_ip_live],
            fields="id,address,vrf,role,assigned_object,assigned_object_type,assigned_object_id",
        )
        nb_ips = [
            {
                "id": ip.id,
                "address": ip.address,
                "vrf": ip.vrf.id if ip.vrf else None,
                "role": str(ip.role).lower(),
                "assigned_object_type": ip.assigned_object_type,
                "assigned_object_id": (
                    ip.assigned_object.id if ip.assigned_object else None
                ),
                "device": (
                    ip.assigned_object.device.name
                    if ip.assigned_object
                    and ip.assigned_object_type == "dcim.interface"
                    else None
                ),
                "interface": (
                    ip.assigned_object.name
                    if ip.assigned_object
                    and ip.assigned_object_type == "dcim.interface"
                    else None
                ),
            }
            for ip in {record.id: record for record in nb_records}.values()
        ]
        job.event(f"retrieved {len(nb_ips)} matching IP address object(s) from NetBox")
        # Keep the fetched state for the diff when planning changes a working record.
        nb_ips_by_id = {ip["id"]: ip.copy() for ip in nb_ips}
        nb_ips_by_host = {}
        for ip in nb_ips:
            host = str(ipaddress.ip_interface(ip["address"]).ip)
            nb_ips_by_host.setdefault(host, []).append(ip)

        # process IP addresses
        job.event("calculating IP address sync actions")
        bulk_update_ip = {}  # {(device, intf, ip): {ip data}}
        bulk_create_ip = {}  # {(device, intf, ip): {ip data}}

        for ip_live in all_ip_live:
            device_name = ip_live.pop("device")
            intf_name = ip_live.pop("interface")
            key = (device_name, intf_name, ip_live["address"])
            # find existing NetBox IPs of same value
            ip_live_no_mask = ip_live["address"].split("/")[0]
            # do IP comparison ignoring mask, in case live and netbox IPs have mask mismatch
            matching_nb_ips = nb_ips_by_host.get(ip_live_no_mask, [])
            # Prefer the matching IP already assigned to the target interface.
            for nb_ip in matching_nb_ips:
                if (
                    nb_ip["assigned_object_type"] == ip_live["assigned_object_type"]
                    and nb_ip["assigned_object_id"] == ip_live["assigned_object_id"]
                ):
                    matching_nb_ips = [nb_ip]
                    break
            else:
                # Restrict fallback matches to the live VRF when VRFs are enforced.
                if not ignore_vrf:
                    matching_nb_ips = [
                        i for i in matching_nb_ips if i["vrf"] == ip_live["vrf"]
                    ]
            # Exclude records owned by non-interface objects while retaining valid
            # interface-assigned and unassigned candidates for reconciliation.
            eligible_nb_ips = [
                i
                for i in matching_nb_ips
                if i["assigned_object_id"] is None
                or i["assigned_object_type"] == "dcim.interface"
            ]
            if matching_nb_ips and not eligible_nb_ips:
                continue
            matching_nb_ips = eligible_nb_ips
            # no existing IP found, create it
            if not matching_nb_ips:
                bulk_create_ip[key] = _ip_payload(ip_live, ignore_vrf)
                continue
            # check if existing IP already assigned to same interface
            for nb_ip in matching_nb_ips:
                if nb_ip["assigned_object_id"]:
                    # ip already assigned to same interface
                    if (
                        nb_ip["assigned_object_type"] == ip_live["assigned_object_type"]
                        and nb_ip["assigned_object_id"] == ip_live["assigned_object_id"]
                    ):
                        # Preserve a shared role already assigned in NetBox.
                        if (
                            nb_ip["role"] in ("anycast", "vip")
                            and ip_live["role"] != "anycast"
                        ):
                            msg = f"found existing NetBox IP with '{nb_ip['role']}' role {nb_ip['address']}, assigning {nb_ip['role']} role to live IP"
                            log.info(msg)
                            job.event(msg)
                            ip_live["role"] = nb_ip["role"]
                        # check if vrf or role need an update
                        if any(
                            nb_ip[k] != ip_live[k]
                            for k in ["role", "vrf"]
                            if (k == "vrf" and not ignore_vrf) or ip_live[k]
                        ):
                            payload = _ip_payload(ip_live, ignore_vrf)
                            payload["id"] = nb_ip["id"]
                            bulk_update_ip[key] = payload
                        else:
                            device_results[device_name]["in_sync"].append(
                                ip_live["address"]
                            )
                        break
            # no IP assigned to same interface
            else:
                # if an unassigned IP exists, update it instead of creating a duplicate
                nb_ip = None
                for candidate_nb_ip in matching_nb_ips:
                    # Prefer reassigning an available IP over creating a duplicate.
                    if not candidate_nb_ip["assigned_object_id"]:
                        nb_ip = candidate_nb_ip
                        break
                if nb_ip:
                    if (
                        nb_ip["role"] in ("anycast", "vip")
                        and ip_live["role"] != "anycast"
                    ):
                        ip_live["role"] = nb_ip["role"]
                    if (
                        ip_live["assigned_object_id"] is None
                        and nb_ip["role"] == ip_live["role"]
                        and (ignore_vrf or nb_ip["vrf"] == ip_live["vrf"])
                    ):
                        device_results[device_name]["in_sync"].append(
                            ip_live["address"]
                        )
                        continue
                    payload = _ip_payload(ip_live, ignore_vrf)
                    payload["id"] = nb_ip["id"]
                    bulk_update_ip[key] = payload

                    # Reflect the planned assignment in the local NetBox snapshot so
                    # that another live interface cannot reuse the same unassigned
                    # record before the bulk update is applied.
                    nb_ip["assigned_object_type"] = ip_live["assigned_object_type"]
                    nb_ip["assigned_object_id"] = ip_live["assigned_object_id"]
                    nb_ip["device"] = device_name
                    nb_ip["interface"] = intf_name
                    nb_ip["role"] = ip_live["role"]
                    if not ignore_vrf:
                        nb_ip["vrf"] = ip_live["vrf"]
                    continue

                for nb_ip in matching_nb_ips:
                    # existing NB IP already assigned to an interface
                    if nb_ip["assigned_object_id"]:
                        # Inherit a shared role from an existing NetBox assignment.
                        if (
                            nb_ip["role"] in ("anycast", "vip")
                            and ip_live["role"] != "anycast"
                        ):
                            msg = f"found existing NetBox IP with '{nb_ip['role']}' role {nb_ip['address']}, using {nb_ip['role']} role for live IP"
                            log.info(msg)
                            job.event(msg)
                            nb_ip_resolved_role = nb_ip["role"]
                            ip_live["role"] = nb_ip["role"]
                        # attempt to resolve IP role
                        else:
                            nb_ip_resolved_role = (
                                resolve_ip_role(
                                    nb_ip["address"], nb_ip["interface"], anycast_nets
                                )
                                or nb_ip["role"]
                            )
                        # add existing IP to updates if its role needs correcting
                        if nb_ip["role"] != nb_ip_resolved_role:
                            nb_ip_key = (
                                nb_ip["device"],
                                nb_ip["interface"],
                                nb_ip["address"],
                            )
                            bulk_update_ip[nb_ip_key] = {
                                "id": nb_ip["id"],
                                "role": nb_ip_resolved_role,
                            }
                        # Shared addresses need a record for each interface.
                        if nb_ip_resolved_role == ip_live["role"] and ip_live[
                            "role"
                        ] in ("anycast", "vip"):
                            bulk_create_ip[key] = _ip_payload(ip_live, ignore_vrf)
                            break
                        # A non-shared address assigned elsewhere is a conflict.
                        if nb_ip_resolved_role not in ("anycast", "vip"):
                            msg = (
                                f"duplicate non anycast, non vip ip found, live IP {device_name}:{intf_name}->{ip_live['address']}, "
                                f"overlaps with Netbox IP {nb_ip['device']}:{nb_ip['interface']}->{nb_ip['address']}"
                            )
                            log.error(msg)
                            ret.errors.append(msg)
                            job.event(msg, severity="ERROR")
                            break

        job.event(
            f"IP address sync actions: {len(bulk_create_ip)} create, "
            f"{len(bulk_update_ip)} update"
        )

        # make sure all devices present in results
        for key in list(bulk_create_ip) + list(bulk_update_ip):
            device_results.setdefault(
                key[0],
                SyncActionSummary().model_dump(),
            )

        # check that update and create payloads have no non-shared duplicate IPs
        # Netbox has a bug allowing to create duplicate IPs in single create request
        job.event("checking IP address payloads for duplicate non-shared addresses")
        ip_address_seen = {}  # {address: [key, ...]}
        for key, ip_data in {**bulk_create_ip, **bulk_update_ip}.items():
            addr = str(ipaddress.ip_interface(key[2]).ip)
            role = ip_data.get("role") or ""
            if role not in ("anycast", "vip"):
                ip_address_seen.setdefault(addr, []).append(key)
        for addr, dup_keys in ip_address_seen.items():
            if len(dup_keys) > 1:
                for key in dup_keys:
                    device_name, intf_name, _ = key
                    msg = (
                        f"found duplicate non-anycast IP {addr} in payload for "
                        f"{device_name}:{intf_name}, skipping"
                    )
                    log.error(msg)
                    ret.errors.append(msg)
                    job.event(msg, severity="ERROR")
                    bulk_create_ip.pop(key, None)
                    bulk_update_ip.pop(key, None)

        # Build the public diff after payload validation so it exactly describes
        # the actions that remain eligible for application.
        full_diff = {
            device_name: {
                "create": [],
                "update": {},
                "delete": [],
                "in_sync": sorted(set(actions["in_sync"])),
            }
            for device_name, actions in device_results.items()
        }
        for key in bulk_create_ip:
            full_diff[key[0]]["create"].append(key[2])
        for key, payload in bulk_update_ip.items():
            current = dict(nb_ips_by_id.get(payload["id"], {}))
            if current.get("role") == "none":
                current["role"] = None
            full_diff[key[0]]["update"][key[2]] = {
                field: {"old_value": current.get(field), "new_value": value}
                for field, value in payload.items()
                if field != "id" and current.get(field) != value
            }
        for actions in full_diff.values():
            actions["create"] = sorted(set(actions["create"]))
            actions["update"] = {
                address: actions["update"][address]
                for address in sorted(actions["update"])
            }
        ret.diff = full_diff

        if dry_run is True:
            job.event(
                "dry-run requested, returning IP address sync plan without changes"
            )
            for key in bulk_create_ip:
                device_name = key[0]
                device_results[device_name]["created"].append(key[2])
            for key in bulk_update_ip:
                device_name = key[0]
                device_results[device_name]["updated"].append(key[2])
            ret.dry_run = True
            return ret
        if not sync_diff_has_changes(full_diff):
            job.event("no IP address sync changes required")
            return ret
        if with_approval:
            ip_preview_result = copy.deepcopy(device_results)
            for key in bulk_create_ip:
                device_name = key[0]
                ip_preview_result[device_name]["created"].append(key[2])
            for key in bulk_update_ip:
                device_name = key[0]
                ip_preview_result[device_name]["updated"].append(key[2])
            if not review_sync_task_result(job, "IP address sync", ip_preview_result):
                ret.status = "skipped"
                ret.result = ip_preview_result
                ret.dry_run = True
                ret.messages.append("review declined; changes were not applied")
                return ret
        # update first, since existing IPs might change role to anycast
        if bulk_update_ip:
            job.event(f"updating {len(bulk_update_ip)} IP address(es)")
            update_items = list(bulk_update_ip.items())
            total_batches = (len(update_items) + batch_size - 1) // batch_size
            for batch_start in range(0, len(update_items), batch_size):
                batch = update_items[batch_start : batch_start + batch_size]
                batch_number = batch_start // batch_size + 1
                msg = f"updating IP address batch {batch_number}/{total_batches} ({len(batch)} address(es))"
                job.event(msg)
                log.info(msg)
                try:
                    nb.ipam.ip_addresses.update([payload for _, payload in batch])
                except Exception as exc:
                    msg = f"failed to update IP address batch {batch_number}/{total_batches}: {exc}"
                    ret.errors.append(msg)
                    ret.failed = True
                    log.error(msg)
                    job.event(msg, severity="ERROR")
                    return ret
                for key, _ in batch:
                    device_name = key[0]
                    ip_address = key[2]
                    device_results[device_name]["updated"].append(ip_address)
            job.event(f"updated {len(bulk_update_ip)} IP addresses")
        else:
            job.event("no IP addresses to update")

        # create new IPs next
        if bulk_create_ip:
            job.event(f"creating {len(bulk_create_ip)} IP address(es)")
            create_items = list(bulk_create_ip.items())
            total_batches = (len(create_items) + batch_size - 1) // batch_size
            for batch_start in range(0, len(create_items), batch_size):
                batch = create_items[batch_start : batch_start + batch_size]
                batch_number = batch_start // batch_size + 1
                msg = f"creating IP address batch {batch_number}/{total_batches} ({len(batch)} address(es))"
                job.event(msg)
                log.info(msg)
                try:
                    nb.ipam.ip_addresses.create([payload for _, payload in batch])
                except Exception as exc:
                    msg = f"failed to create IP address batch {batch_number}/{total_batches}: {exc}"
                    ret.errors.append(msg)
                    ret.failed = True
                    log.error(msg)
                    job.event(msg, severity="ERROR")
                    return ret
                for key, _ in batch:
                    device_name = key[0]
                    ip_address = key[2]
                    device_results[device_name]["created"].append(ip_address)
            job.event(f"created {len(bulk_create_ip)} IP addresses")
        else:
            job.event("no IP addresses to create")

        job.event("IP address sync complete")

        return ret

    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=SyncDevicePrefixesInput,
        output=SyncDevicePrefixesResult,
        mcp={
            "annotations": {
                "title": "Sync Device Prefixes",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def sync_device_prefixes(
        self,
        job: Job,
        instance: Union[None, str] = None,
        dry_run: bool = False,
        with_approval: bool = False,
        timeout: int = 600,
        devices: Union[None, list] = None,
        branch: str = None,
        ignore_ranges: Union[None, str, list] = None,
        ignore_vrf: bool = True,
        ignore_site: bool = True,
        filter_by_name: Union[None, str] = None,
        filter_by_description: Union[None, str] = None,
        filter_by_prefix: Union[None, str] = None,
        batch_size: int = 1000,
        **kwargs: Any,
    ) -> Result:
        """Synchronize prefixes derived from live interface addresses into NetBox.

        Prefixes are collected from the Nornir TTP ``interfaces`` getter without
        requiring corresponding NetBox interfaces. Existing prefixes are matched
        by prefix alone when ``ignore_vrf=True`` and by prefix plus VRF otherwise.
        Site association is left unchanged by default. When ``ignore_site=False``,
        the site of the alphabetically first device reporting a prefix is used.
        With VRF matching enabled, named VRFs must already exist in NetBox.
        Missing VRFs are reported through ``resources_failed``, including in dry runs.

        Args:
            job: NorFab Job object containing relevant metadata.
            instance: NetBox instance name.
            dry_run: Return the reconciliation plan without writing to NetBox.
            with_approval: Preview changes and ask for review before applying them.
            timeout: Timeout in seconds for Nornir parsing and host resolution.
            devices: Explicit device names to collect prefixes from.
            branch: NetBox Branching plugin branch name.
            ignore_ranges: Exclude derived prefixes fully contained in these ranges.
            ignore_vrf: Ignore live VRFs and preserve existing prefix VRFs.
            ignore_site: Ignore device sites and preserve existing prefix scopes.
            filter_by_name: Interface-name glob filter.
            filter_by_description: Interface-description glob filter.
            filter_by_prefix: Include prefixes within this network only.
            batch_size: Maximum prefixes per NetBox write request.
            **kwargs: Nornir host filter arguments.

        Returns:
            Result: Per-device ``created``, ``updated``, and ``in_sync`` prefix lists.
                ``Result.diff`` contains a per-device reconciliation plan with
                ``create``, ``update``, ``delete``, and ``in_sync`` actions;
                ``delete`` is always empty because this task does not delete prefixes.
                Applied writes are credited to devices whose state they satisfy.
                A device at a different site can retain drift after a shared write.
                Devices without an interface parser are listed in
                ``resources_unsupported``.

        Raises:
            ValueError: If batch size or a network filter is invalid.
        """
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        ignore_nets = [
            ipaddress.ip_network(value, strict=False)
            for value in (
                [ignore_ranges]
                if isinstance(ignore_ranges, str)
                else ignore_ranges or DEFAULT_IGNORE_RANGES
            )
        ]
        filter_net = (
            ipaddress.ip_network(filter_by_prefix, strict=False)
            if filter_by_prefix
            else None
        )

        instance = instance or self.default_instance
        ret = Result(
            task=f"{self.name}:sync_device_prefixes",
            result={},
            diff={},
            resources=[instance],
            dry_run=dry_run,
        )
        devices = list(devices or [])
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

        # Validate device selection before asking Nornir to collect live data.
        nb = self._get_pynetbox(instance, branch=branch, job=job)
        device_sites = {
            device.name: device.site.id
            for device in self.bulk_filter(
                nb.dcim.devices, name=devices, fields="name,site"
            )
        }
        for device in devices:
            if device not in device_sites:
                msg = f"{device} - device not found in Netbox"
                log.error(msg)
                ret.errors.append(msg)
                job.event(msg, severity="ERROR")
                ret.resources_failed.append(device)
        devices = [device for device in devices if device in device_sites]
        if not devices:
            ret.failed = True
            return ret

        live_interfaces = collect_live_interface_ip_data(
            client=self.client,
            job=job,
            ret=ret,
            devices=devices,
            timeout=timeout,
            filter_by_name=filter_by_name,
            filter_by_description=filter_by_description,
        )
        devices = [
            device for device in devices if device not in ret.resources_unsupported
        ]
        if not devices:
            ret.failed = bool(ret.errors)
            return ret

        job.event("collecting live prefix candidates")
        live_prefixes = {}
        prefix_devices = {}
        failed_devices = set(ret.resources_failed)
        for device in devices:
            if device in failed_devices:
                continue
            if device not in live_interfaces:
                msg = f"{device} - no live interface data returned"
                ret.errors.append(msg)
                job.event(msg, severity="ERROR")
                failed_devices.add(device)
                continue

            identities = set()
            for interface in live_interfaces[device].values():
                vrf = interface["vrf"] or ""
                if ignore_vrf or vrf.lower() in ("global", "default"):
                    vrf = ""
                for address in (interface.get("ipv4_addresses") or []) + (
                    interface.get("ipv6_addresses") or []
                ):
                    network = ipaddress.ip_interface(str(address["ip"])).network
                    if any(
                        network.version == ignored.version
                        and network.subnet_of(ignored)
                        for ignored in ignore_nets
                    ):
                        continue
                    if filter_net and (
                        network.version != filter_net.version
                        or not network.subnet_of(filter_net)
                    ):
                        continue
                    identities.add((str(network), vrf))

            # An empty entry identifies successful collection with no candidates.
            fields = {} if ignore_site else {"site": device_sites[device]}
            live_prefixes[device] = dict.fromkeys(sorted(identities), fields)
            for key in live_prefixes[device]:
                prefix_devices.setdefault(key, []).append(device)

        ret.resources_failed = sorted(failed_devices)
        if not live_prefixes:
            ret.failed = True
            return ret

        # Prefix existence is independent of device interface/IP assignments.
        records = {}
        if prefix_devices:
            job.event(f"collected {len(prefix_devices)} unique prefix candidate(s)")
            for record in self.bulk_filter(
                nb.ipam.prefixes,
                prefix=sorted({prefix for prefix, _ in prefix_devices}),
                fields="id,prefix,vrf,scope_type,scope_id",
            ):
                vrf = "" if ignore_vrf or not record.vrf else record.vrf.name
                key = (record.prefix, vrf)
                if key in prefix_devices and (
                    key not in records or record.id < records[key].id
                ):
                    records[key] = record
        current_fields = {}
        for key, record in records.items():
            fields = {}
            if not ignore_site:
                fields["site"] = (
                    record.scope_id if record.scope_type == "dcim.site" else None
                )
            current_fields[key] = fields

        # Project shared records onto each device so site drift stays device-specific.
        netbox_prefixes = {
            device: {key: current_fields[key] for key in prefixes if key in records}
            for device, prefixes in live_prefixes.items()
        }

        diff = self.make_diff(live_prefixes, netbox_prefixes)
        required_vrfs = {
            vrf
            for prefix, vrf in prefix_devices
            if vrf and (prefix, vrf) not in records
        }
        vrf_ids = {}
        if required_vrfs:
            for vrf in self.bulk_filter(
                nb.ipam.vrfs, name=sorted(required_vrfs), fields="id,name"
            ):
                if vrf.name in required_vrfs:
                    vrf_ids.setdefault(vrf.name, vrf.id)
        missing_vrfs = required_vrfs - vrf_ids.keys()
        for vrf in sorted(missing_vrfs):
            msg = f"required VRF '{vrf}' not found in NetBox; sync VRFs before prefixes"
            log.error(msg)
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
        for (_, vrf), contributors in prefix_devices.items():
            if vrf in missing_vrfs:
                failed_devices.update(contributors)
        ret.resources_failed = sorted(failed_devices)

        labels = {}
        for device, prefixes in live_prefixes.items():
            counts = Counter(prefix for prefix, _ in prefixes)
            names = {
                (prefix, vrf): (
                    f"{prefix} (VRF: {vrf or 'global'})"
                    if counts[prefix] > 1
                    else prefix
                )
                for prefix, vrf in prefixes
            }
            labels[device] = names
            actions = diff[device]
            ret.diff[device] = {
                "create": sorted(names[key] for key in actions["create"]),
                "update": {
                    names[key]: actions["update"][key]
                    for key in sorted(actions["update"])
                },
                "delete": [],
                "in_sync": sorted(names[key] for key in actions["in_sync"]),
            }
            ret.result[device] = {
                "created": ret.diff[device]["create"] if dry_run else [],
                "updated": sorted(ret.diff[device]["update"]) if dry_run else [],
                "deleted": [],
                "in_sync": ret.diff[device]["in_sync"],
            }
        if not prefix_devices:
            job.event("no prefixes found in live data")
            return ret
        if dry_run:
            return ret

        # Devices were sorted before collection. The first contributor selects
        # the shared write, and only matching contributors receive credit.
        updates = []
        creates = []
        for key, contributors in prefix_devices.items():
            prefix, vrf = key
            if vrf in missing_vrfs:
                continue
            winner = contributors[0]
            fields = live_prefixes[winner][key]
            record = records.get(key)
            if record is not None and fields == current_fields[key]:
                continue
            payload = {"id": record.id} if record is not None else {"prefix": prefix}
            if record is None and vrf:
                payload["vrf"] = vrf_ids[vrf]
            if not ignore_site:
                payload.update(scope_type="dcim.site", scope_id=fields["site"])
            satisfied = [
                device
                for device in contributors
                if live_prefixes[device][key] == fields
            ]
            if record is None:
                creates.append((key, payload, satisfied))
            else:
                updates.append((key, payload, satisfied))

        if not updates and not creates:
            if not missing_vrfs:
                job.event("no prefix sync changes required")
            return ret
        if with_approval and not review_sync_task_result(job, "prefix sync", ret.diff):
            ret.status = "skipped"
            ret.dry_run = True
            ret.messages.append("review declined; changes were not applied")
            for device, actions in ret.diff.items():
                ret.result[device]["created"] = actions["create"]
                ret.result[device]["updated"] = sorted(actions["update"])
            return ret

        if updates:
            total_batches = (len(updates) + batch_size - 1) // batch_size
            for offset in range(0, len(updates), batch_size):
                batch = updates[offset : offset + batch_size]
                batch_number = offset // batch_size + 1
                payloads = [payload for _, payload, _ in batch]
                msg = f"updating prefix batch {batch_number}/{total_batches} ({len(batch)} prefix(es))"
                job.event(msg)
                log.info(msg)
                error = None
                try:
                    written = nb.ipam.prefixes.update(payloads)
                except Exception as exc:
                    error = str(exc)
                if error is not None or not written or len(written) != len(batch):
                    msg = f"failed to update prefix batch {batch_number}/{total_batches}: {error or 'incomplete response'}"
                    log.error(msg)
                    ret.errors.append(msg)
                    job.event(msg, severity="ERROR")
                    ret.failed = True
                    for _, _, devices in updates[offset:] + creates:
                        failed_devices.update(devices)
                    break
                for key, _, devices in batch:
                    for device in devices:
                        ret.result[device]["updated"].append(labels[device][key])
            else:
                job.event(f"updated {len(updates)} prefix(es)")

        if creates and not ret.failed:
            total_batches = (len(creates) + batch_size - 1) // batch_size
            for offset in range(0, len(creates), batch_size):
                batch = creates[offset : offset + batch_size]
                batch_number = offset // batch_size + 1
                payloads = [payload for _, payload, _ in batch]
                msg = f"creating prefix batch {batch_number}/{total_batches} ({len(batch)} prefix(es))"
                job.event(msg)
                log.info(msg)
                error = None
                try:
                    written = nb.ipam.prefixes.create(payloads)
                except Exception as exc:
                    error = str(exc)
                if error is not None or not written or len(written) != len(batch):
                    msg = f"failed to create prefix batch {batch_number}/{total_batches}: {error or 'incomplete response'}"
                    log.error(msg)
                    ret.errors.append(msg)
                    job.event(msg, severity="ERROR")
                    ret.failed = True
                    for _, _, devices in creates[offset:]:
                        failed_devices.update(devices)
                    break
                for key, _, devices in batch:
                    for device in devices:
                        ret.result[device]["created"].append(labels[device][key])
            else:
                job.event(f"created {len(creates)} prefix(es)")

        ret.resources_failed = sorted(failed_devices)
        for actions in ret.result.values():
            for values in actions.values():
                values.sort()
        if not ret.failed:
            job.event("device prefix sync complete")
        return ret
