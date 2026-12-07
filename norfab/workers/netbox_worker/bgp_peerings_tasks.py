import fnmatch
import ipaddress
import logging
from typing import Any, Dict, List, Union

from jinja2 import Environment, StrictUndefined

from norfab.core.worker import Job, Task
from norfab.models import Result
from norfab.utils.text import expand_alphanumeric_range, slugify

from .netbox_models import (
    CreateBgpPeeringInput,
    CreateBgpPeeringResult,
    GetBgpPeeringsInput,
    GetBgpPeeringsResult,
    NetboxFastApiArgs,
    SyncActionSummary,
    SyncActionSummaryMap,
    SyncBgpPeeringsInput,
    SyncBgpPeeringsResult,
    UpdateBgpPeeringInput,
    UpdateBgpPeeringResult,
)
from .netbox_worker_utilities import (
    apply_description_policy,
    merge_array_values,
    merge_resolved_custom_fields,
    resolve_ip,
    resolve_vrf,
    review_sync_task_result,
    sync_diff_has_changes,
)

log = logging.getLogger(__name__)

BGP_NAME_TEMPLATE_ENV = Environment(undefined=StrictUndefined, autoescape=False)


# ---------------------------------------------------------------------------
# Module-level helper functions — used by create_bgp_peering, update_bgp_peering,
# and sync_bgp_peerings
# ---------------------------------------------------------------------------


def resolve_asn(
    asn_str: Union[None, str],
    nb: Any,
    rir_id: Union[None, int],
    job: Job,
    ret: Result,
    worker_name: str,
    lookup_cache: Union[None, dict] = None,
) -> Union[int, None]:
    """Resolve or create an ASN, return its NetBox ID or None."""
    if not asn_str:
        return None
    try:
        asn_int = int(asn_str)
    except (ValueError, TypeError):
        return None
    if lookup_cache is None:
        lookup_cache = {}
    cache_key = ("asn", asn_int)
    if cache_key in lookup_cache:
        return lookup_cache[cache_key]
    existing = list(nb.ipam.asns.filter(asn=asn_int))
    if existing:
        asn_id = existing[0].id
        lookup_cache[cache_key] = asn_id
        return asn_id
    if not rir_id:
        msg = f"cannot create ASN '{asn_str}': no RIR provided, use 'rir' parameter"
        job.event(msg, severity="WARNING")
        log.warning(f"{worker_name} - {msg}")
        ret.errors.append(msg)
        lookup_cache[cache_key] = None
        return None
    try:
        new_asn = nb.ipam.asns.create(asn=asn_int, rir=rir_id)
        msg = f"created ASN '{asn_str}' in NetBox IPAM"
        job.event(msg)
        log.info(f"{worker_name} - {msg}")
        lookup_cache[cache_key] = new_asn.id
        return new_asn.id
    except Exception as e:
        msg = f"failed to create ASN '{asn_str}': {e}"
        job.event(msg, severity="ERROR")
        log.error(f"{worker_name} - {msg}")
        ret.errors.append(msg)
        lookup_cache[cache_key] = None
        return None


def resolve_prefix(
    prefix: str,
    nb: Any,
    job: Job,
    ret: Result,
    worker_name: str,
    session_name: str,
    lookup_cache: dict,
) -> Union[int, None]:
    """Return the first exact prefix ID across VRFs or create a global prefix."""
    cache_key = ("bgp_remote_prefix", prefix)
    if cache_key in lookup_cache:
        return lookup_cache[cache_key]
    try:
        existing = next(iter(nb.ipam.prefixes.filter(prefix=prefix)), None)
        if existing is None:
            existing = nb.ipam.prefixes.create(prefix=prefix)
            job.event(f"created remote prefix '{prefix}' in NetBox IPAM")
        lookup_cache[cache_key] = existing.id
        return existing.id
    except Exception as exc:
        msg = f"failed to resolve remote prefix '{prefix}' for session '{session_name}': {exc}"
        job.event(msg, severity="ERROR")
        log.error(f"{worker_name} - {msg}")
        ret.errors.append(msg)
        return None


def resolve_prefix_list(
    name: Union[None, str],
    nb: Any,
    job: Job,
    ret: Result,
    worker_name: str,
    family: Union[None, str] = None,
) -> Union[int, None]:
    """Resolve or create a prefix list; optionally scoped by address family."""
    if not name:
        return None
    if family:
        results = list(nb.plugins.bgp.prefix_list.filter(name=name, family=family))
    else:
        results = list(nb.plugins.bgp.prefix_list.filter(name=name))
    existing = results[0] if results else None
    if existing:
        return existing.id
    create_kwargs = {"name": name}
    if family is not None:
        create_kwargs["family"] = family
    try:
        new_obj = nb.plugins.bgp.prefix_list.create(**create_kwargs)
        msg = f"created prefix list '{name}' in NetBox"
        job.event(msg)
        log.info(f"{worker_name} - {msg}")
        return new_obj.id
    except Exception as e:
        msg = f"failed to create prefix list '{name}' in NetBox: {e}"
        job.event(msg, severity="ERROR")
        log.error(f"{worker_name} - {msg}")
        ret.errors.append(msg)
        return None


def resolve_route_policy(
    name: Union[None, str], nb: Any, job: Job, ret: Result, worker_name: str
) -> Union[int, None]:
    """Resolve or create a routing policy."""
    if not name:
        return None
    results = list(nb.plugins.bgp.routing_policy.filter(name=name))
    existing = results[0] if results else None
    if existing:
        return existing.id
    try:
        new_obj = nb.plugins.bgp.routing_policy.create(name=name)
        msg = f"created routing policy '{name}' in NetBox"
        job.event(msg)
        log.info(f"{worker_name} - {msg}")
        return new_obj.id
    except Exception as e:
        msg = f"failed to create routing policy '{name}' in NetBox: {e}"
        job.event(msg, severity="ERROR")
        log.error(f"{worker_name} - {msg}")
        ret.errors.append(msg)
        return None


def resolve_peer_group(
    name: Union[None, str], nb: Any, job: Job, ret: Result, worker_name: str
) -> Union[int, None]:
    """Resolve or create a peer group."""
    if not name:
        return None
    results = list(nb.plugins.bgp.peer_group.filter(name=name))
    existing = results[0] if results else None
    if existing:
        return existing.id
    try:
        new_obj = nb.plugins.bgp.peer_group.create(name=name)
        msg = f"created peer group '{name}' in NetBox"
        job.event(msg)
        log.info(f"{worker_name} - {msg}")
        return new_obj.id
    except Exception as e:
        msg = f"failed to create peer group '{name}' in NetBox: {e}"
        job.event(msg, severity="ERROR")
        log.error(f"{worker_name} - {msg}")
        ret.errors.append(msg)
        return None


def get_addr_family(address: str) -> str:
    """Return 'ipv4' or 'ipv6' based on the IP address version."""
    try:
        return "ipv6" if ipaddress.ip_address(address).version == 6 else "ipv4"
    except Exception:
        return "ipv4"


def get_p2p_peer_ip(cidr: str) -> Union[None, str]:
    """Return the peer IP for a P2P subnet (/30, /31, /127) or None for other prefixes."""
    try:
        iface = ipaddress.ip_interface(cidr)
        prefix_len = iface.network.prefixlen
        version = iface.version
        if version == 4 and prefix_len in (30, 31):
            hosts = [h for h in iface.network.hosts() if h != iface.ip]
            return str(hosts[0]) if hosts else None
        if version == 6 and prefix_len == 127:
            addresses = [a for a in iface.network if a != iface.ip]
            return str(addresses[0]) if addresses else None
        return None
    except Exception:
        return None


def _cached_bgp_ip_object(address: Union[None, str], lookup_cache: dict) -> Any:
    """Return a cached pynetbox IP address object for a bare IP address."""
    if not address:
        return None
    return lookup_cache.get(("ip_address_object", str(address)))


def _cached_bgp_device_info(device_name: Union[None, str], lookup_cache: dict) -> dict:
    """Return cached device ID/site/data dict used by create/update payload code."""
    if not device_name:
        return {}
    device_obj = lookup_cache.get(("device_object", device_name))
    if not device_obj:
        return {}
    site_name = device_obj.site.name
    return {
        "id": lookup_cache.get(("device", device_name), device_obj.id),
        "site_id": lookup_cache.get(("site", site_name), device_obj.site.id),
        "data": dict(device_obj),
    }


def _bgp_session_template_context(session: dict, lookup_cache: dict) -> dict:
    """Build the Jinja2 context for BGP session name rendering."""
    context = dict(session)
    # Bulk entries may omit VRF; the default name template still needs it.
    context.setdefault("vrf", context.get("vrf") or "default")
    device_name = session.get("device")
    remote_device = session.get("remote_device")
    if not remote_device:
        ip_obj = _cached_bgp_ip_object(session.get("remote_address"), lookup_cache)
        remote_device = _remote_device_from_ip(ip_obj)
    context.setdefault("remote_prefix", None)
    context.pop("device", None)
    context.pop("remote_device", None)
    device_obj = lookup_cache.get(("device_object", device_name))
    remote_device_obj = lookup_cache.get(("device_object", remote_device))
    if device_obj is not None:
        context["device"] = device_obj
    if remote_device_obj is not None:
        context["remote_device"] = remote_device_obj
    return context


def render_bgp_session_name(
    name_template: str, session: dict, lookup_cache: dict
) -> str:
    """Render a BGP session name using a Jinja2 template and cached NetBox objects."""
    context = _bgp_session_template_context(session, lookup_cache)
    return BGP_NAME_TEMPLATE_ENV.from_string(name_template).render(**context)


def _remote_device_from_ip(ip_obj: Any) -> Union[None, str]:
    assigned_object = getattr(ip_obj, "assigned_object", None)
    remote_device = getattr(assigned_object, "device", None)
    return getattr(remote_device, "name", None)


def resolve_local_ip_via_peer(
    device_name: str, remote_address: str, nb: Any
) -> Union[None, str]:
    """
    Resolve a local IP address for a device by looking up the subnet of the peer IP.

    Queries NetBox for the ``remote_address`` IP to determine its containing prefix,
    then searches for IP addresses assigned to interfaces of ``device_name`` that
    fall within the same prefix.  Returns the host part of that IP if exactly one
    match is found, ``None`` otherwise.

    Args:
        device_name: Local device name.
        remote_address: Remote peer IP address string (without mask).
        nb: pynetbox API instance.

    Returns:
        Local IP address string (without mask) or ``None``.
    """
    # Find the containing prefix for the remote IP
    prefixes = list(nb.ipam.prefixes.filter(contains=remote_address))
    if not prefixes:
        log.error(
            f"failed to resolve local ip via peer - no prefix found containing '{remote_address}' in NetBox IPAM"
        )
        return None

    # Use the most specific (longest prefix) containing subnet
    prefix_obj = max(prefixes, key=lambda p: int(p.prefix.split("/")[1]))
    subnet = ipaddress.ip_network(prefix_obj.prefix, strict=False)
    # Find all IPs assigned to device_name interfaces within that subnet
    device_ips = list(
        nb.ipam.ip_addresses.filter(
            device=device_name,
            parent=str(subnet),
        )
    )

    if not device_ips:
        log.error(
            f"failed to resolve local ip via peer - no IP address found for device '{device_name}' "
            f"within subnet '{subnet}' (peer '{remote_address}')"
        )
        return None

    if len(device_ips) > 1:
        found = [ip.address for ip in device_ips]
        log.error(
            f"failed to resolve local ip via peer - multiple IPs found for device '{device_name}' "
            f"within subnet '{subnet}' (peer '{remote_address}'): {found}; "
            "cannot determine local address unambiguously"
        )
        return None

    return device_ips[0].address.split("/")[0]


def normalise_nb_bgp_session(nb_session: dict, vrf_custom_field: str = "vrf") -> dict:
    """Normalise a NetBox BGP session plain dict into a flat comparable dict.

    Accepts either a raw ``dict(pynetbox_obj)`` or a session dict returned by
    ``get_bgp_peerings``. Nested objects are flattened to comparable values so the
    result can be compared directly with ``make_diff``.

    Args:
        nb_session: Raw NetBox BGP session dict.
        vrf_custom_field: Name of the BGP session custom field that holds the
            VRF object reference (e.g. ``"vrf"`` or ``"tenant_vrf"``).  The
            field must be of type **Object** in NetBox pointing to the VRF
            content-type.  The value is always read from
            ``custom_fields[vrf_custom_field]``.
    """
    ret = {
        "id": nb_session["id"],
        "name": nb_session["name"],
        "description": nb_session.get("description") or "",
        "local_address": nb_session["local_address"]["address"].split("/")[0],
        "local_as": nb_session["local_as"]["asn"],
        "remote_address": (
            (nb_session.get("remote_address") or {}).get("address") or ""
        ).split("/")[0]
        or None,
        "remote_prefix": (nb_session.get("remote_prefix") or {}).get("prefix"),
        "remote_as": nb_session["remote_as"]["asn"],
        "status": nb_session["status"]["value"],
        "peer_group": (
            nb_session["peer_group"]["name"] if nb_session.get("peer_group") else None
        ),
        "import_policies": [p["name"] for p in nb_session.get("import_policies") or []],
        "export_policies": [p["name"] for p in nb_session.get("export_policies") or []],
        "prefix_list_in": (
            nb_session["prefix_list_in"]["name"]
            if nb_session.get("prefix_list_in")
            else None
        ),
        "prefix_list_out": (
            nb_session["prefix_list_out"]["name"]
            if nb_session.get("prefix_list_out")
            else None
        ),
    }

    if vrf_custom_field:
        ret["vrf"] = (
            (nb_session.get("custom_fields") or {}).get(vrf_custom_field) or {}
        ).get("name")

    return ret


def bgp_session_matches_filters(
    session: dict,
    filter_by_remote_as: Union[None, List[int]] = None,
    filter_by_peer_group: Union[None, list] = None,
    filter_by_description: Union[None, str] = None,
    ignore_peer_nets: Union[None, list] = None,
) -> bool:
    """Return True when a normalised BGP session matches sync filters."""
    if filter_by_remote_as and session["remote_as"] not in filter_by_remote_as:
        return False
    if filter_by_peer_group and session.get("peer_group") not in filter_by_peer_group:
        return False
    if filter_by_description and not fnmatch.fnmatch(
        session.get("description") or "", filter_by_description
    ):
        return False
    if ignore_peer_nets:
        if session.get("remote_prefix"):
            peer_prefix = ipaddress.ip_network(session["remote_prefix"])
            return not any(
                net.version == peer_prefix.version and peer_prefix.subnet_of(net)
                for net in ignore_peer_nets
            )
        peer_ip = ipaddress.ip_address(session["remote_address"])
        return not any(peer_ip in net for net in ignore_peer_nets)
    return True


def _normalise_bgp_identity_ip(address: Any) -> Union[None, str]:
    """Canonicalize an IP address for BGP identity comparison."""
    if not address:
        return None
    address = str(address)
    try:
        return str(ipaddress.ip_interface(address).ip)
    except ValueError:
        return address.split("/")[0]


def _normalise_bgp_identity_asn(asn: Any) -> Any:
    """Return ASN as int where possible for BGP identity comparison."""
    if asn is None:
        return None
    try:
        return int(asn)
    except (TypeError, ValueError):
        return asn


def bgp_session_identity(device_name: str, session: dict) -> tuple:
    """Return sync identity tuple for a BGP session."""
    return (
        device_name,
        _normalise_bgp_identity_ip(session.get("local_address")),
        _normalise_bgp_identity_asn(session.get("local_as")),
        session.get("remote_prefix")
        or _normalise_bgp_identity_ip(session.get("remote_address")),
        _normalise_bgp_identity_asn(session.get("remote_as")),
    )


def bgp_session_name_from_identity_diff(
    identity_diff: dict, source_data: dict, target_data: dict
) -> dict:
    """Convert identity-keyed BGP diff to the public name-keyed shape."""
    name_diff = {}
    for device_name, actions in identity_diff.items():
        name_diff[device_name] = {
            "create": [],
            "delete": [],
            "update": {},
            "in_sync": [],
        }
        for identity in actions["create"]:
            session_data = source_data.get(device_name, {}).get(identity, {})
            name_diff[device_name]["create"].append(session_data.get("name"))
        for identity in actions["delete"]:
            session_data = target_data.get(device_name, {}).get(identity, {})
            name_diff[device_name]["delete"].append(session_data.get("name"))
        for identity, field_changes in actions["update"].items():
            session_data = target_data.get(device_name, {}).get(identity, {})
            name = (
                session_data.get("name") or source_data[device_name][identity]["name"]
            )
            name_diff[device_name]["update"][name] = field_changes
        for identity in actions["in_sync"]:
            session_data = target_data.get(device_name, {}).get(identity, {})
            name_diff[device_name]["in_sync"].append(session_data.get("name"))

        name_diff[device_name]["create"] = sorted(
            name for name in name_diff[device_name]["create"] if name
        )
        name_diff[device_name]["delete"] = sorted(
            name for name in name_diff[device_name]["delete"] if name
        )
        name_diff[device_name]["in_sync"] = sorted(
            name for name in name_diff[device_name]["in_sync"] if name
        )
        name_diff[device_name]["update"] = {
            name: changes
            for name, changes in name_diff[device_name]["update"].items()
            if name
        }
    return name_diff


def resolve_bgp_session_payload_fields(
    fields: dict,
    nb: Any,
    rir_id: Union[None, int],
    job: Job,
    ret: Result,
    worker_name: str,
    addr_family: str,
    lookup_cache: Union[None, dict] = None,
    vrf_custom_field: str = "vrf",
) -> dict:
    """Resolve BGP session field name/value pairs to a partial NetBox API payload dict.

    Accepts a flat ``{field: desired_value}`` mapping and resolves each value to the
    corresponding NetBox object ID.  Returns a partial payload dict ready to be merged
    into a create or update payload.

    ``import_policies`` / ``export_policies`` values may be either a list of policy
    names or a pipe-separated string; both forms are handled.

    ``lookup_cache`` is an optional dict shared across multiple calls within the same
    task invocation to avoid redundant NetBox lookups for IP address / ASN / VRF /
    peer group / routing policy / prefix list objects.
    """
    if lookup_cache is None:
        lookup_cache = {}
    payload = {}
    for field, value in fields.items():
        if field in ("local_address", "remote_address"):
            ip_id = resolve_ip(value, nb, job, ret, worker_name, lookup_cache)
            if ip_id:
                payload[field] = ip_id
        elif field in ("local_as", "remote_as"):
            asn_id = resolve_asn(value, nb, rir_id, job, ret, worker_name, lookup_cache)
            if asn_id:
                payload[field] = asn_id
        elif field in ("name", "description", "status"):
            payload[field] = value
        elif field == "tags":
            payload[field] = value
        elif field == "custom_fields":
            # A separate VRF update must take precedence over the old value
            # included in the merged custom-field dictionary.
            payload["custom_fields"] = {
                **value,
                **payload.get("custom_fields", {}),
            }
        elif field == "vrf":
            if not vrf_custom_field:
                pass
            elif value:
                cache_key = ("vrf", value)
                if cache_key not in lookup_cache:
                    lookup_cache[cache_key] = resolve_vrf(
                        value, nb, job, ret, worker_name
                    )
                vrf_id = lookup_cache[cache_key]
                payload.setdefault("custom_fields", {})[vrf_custom_field] = vrf_id
            else:
                payload.setdefault("custom_fields", {})[vrf_custom_field] = None
        elif field == "peer_group":
            if value:
                cache_key = ("peer_group", value)
                if cache_key not in lookup_cache:
                    lookup_cache[cache_key] = resolve_peer_group(
                        value, nb, job, ret, worker_name
                    )
                payload["peer_group"] = lookup_cache[cache_key]
            else:
                payload["peer_group"] = None
        elif field in ("import_policies", "export_policies"):
            policies = (
                value
                if isinstance(value, list)
                else [p for p in value.split("|") if p] if value else []
            )
            ids = []
            for p_name in policies:
                cache_key = ("route_policy", p_name)
                if cache_key not in lookup_cache:
                    lookup_cache[cache_key] = resolve_route_policy(
                        p_name, nb, job, ret, worker_name
                    )
                if lookup_cache[cache_key]:
                    ids.append(lookup_cache[cache_key])
            payload[field] = ids
        elif field in ("prefix_list_in", "prefix_list_out"):
            if value:
                cache_key = ("prefix_list", value, addr_family)
                if cache_key not in lookup_cache:
                    lookup_cache[cache_key] = resolve_prefix_list(
                        value, nb, job, ret, worker_name, family=addr_family
                    )
                payload[field] = lookup_cache[cache_key]
            else:
                payload[field] = None
    return payload


def _resolve_rir_id(
    rir: Union[None, str],
    nb: Any,
    job: Job,
    worker_name: str,
    lookup_cache: Union[None, dict] = None,
) -> Union[None, int]:
    """Resolve RIR name to its NetBox ID; log a warning when not found."""
    if not rir:
        return None
    if lookup_cache is None:
        lookup_cache = {}
    cache_key = ("rir", rir)
    if cache_key in lookup_cache:
        return lookup_cache[cache_key]
    rir_obj = nb.ipam.rirs.get(name=rir)
    if rir_obj:
        lookup_cache[cache_key] = rir_obj.id
        return rir_obj.id
    msg = f"RIR '{rir}' not found in NetBox, ASN creation will fail if needed"
    job.event(msg, severity="WARNING")
    log.warning(f"{worker_name} - {msg}")
    lookup_cache[cache_key] = None
    return None


def _resolve_vrf_custom_field(
    vrf_custom_field: str, nb: Any, job: Job, worker_name: str
) -> Union[str, bool]:
    """Check that vrf_custom_field exists as a custom field in NetBox.

    Queries the NetBox extras API.  Returns the field name unchanged when found,
    or ``False`` when the custom field does not exist so callers can skip VRF
    handling entirely.
    """
    if not vrf_custom_field:
        return False
    try:
        cf = nb.extras.custom_fields.get(name=vrf_custom_field)
    except Exception as exc:
        msg = f"failed to verify custom field '{vrf_custom_field}' in NetBox: {exc}"
        job.event(msg, severity="WARNING")
        log.warning(f"{worker_name} - {msg}")
        return False
    if cf is None:
        msg = f"BGP session custom field '{vrf_custom_field}' not found in NetBox, VRF handling disabled"
        job.event(msg, severity="WARNING")
        log.warning(f"{worker_name} - {msg}")
        return False
    return vrf_custom_field


def preseed_bgp_lookup_cache(
    nb: Any,
    bgp_sessions: List[dict],
    lookup_cache: dict,
    job: Job,
    bulk_filter: Any,
    worker_name: str,
) -> None:
    """Bulk-populate lookup_cache for validated BGP session IP, device, ASN, and VRF IDs."""
    lookup_cache = lookup_cache if lookup_cache is not None else {}
    ip_values, device_names, asn_values, vrf_values = set(), set(), set(), set()

    for session in bgp_sessions:
        local_address = session.get("local_address")
        remote_address = session["remote_address"]
        if local_address and ("ip_address_object", local_address) not in lookup_cache:
            ip_values.add(local_address)
        if remote_address and ("ip_address_object", remote_address) not in lookup_cache:
            ip_values.add(remote_address)

        device_name = session["device"]
        remote_device = session.get("remote_device")
        if ("device_object", device_name) not in lookup_cache:
            device_names.add(device_name)
        if remote_device and ("device_object", remote_device) not in lookup_cache:
            device_names.add(remote_device)

        if "local_as" in session and session["local_as"] is not None:
            local_as = int(session["local_as"])
            if ("asn", local_as) not in lookup_cache:
                asn_values.add(local_as)

        if "remote_as" in session and session["remote_as"] is not None:
            remote_as = int(session["remote_as"])
            if ("asn", remote_as) not in lookup_cache:
                asn_values.add(remote_as)

        vrf = session.get("vrf")
        if (
            vrf
            and str(vrf).lower() not in ["global", "default"]
            and ("vrf", vrf) not in lookup_cache
        ):
            vrf_values.add(vrf)

    try:
        if ip_values:
            nb_ips = bulk_filter(
                nb.ipam.ip_addresses,
                address=list(ip_values),
                fields="id,address,assigned_object",
            )
            for ip_obj in nb_ips:
                address = ip_obj.address.split("/")[0]
                lookup_cache[("ip_address_object", address)] = ip_obj
                lookup_cache[("ip", address)] = ip_obj.id
                remote_device = _remote_device_from_ip(ip_obj)
                if (
                    remote_device
                    and ("device_object", remote_device) not in lookup_cache
                ):
                    device_names.add(remote_device)
            job.event(
                f"pre-seeded BGP IP lookup cache with {len(nb_ips)} NetBox IP object(s)"
            )

        if device_names:
            nb_devices = bulk_filter(
                nb.dcim.devices,
                name=list(device_names),
                fields="id,name,platform,site,device_type",
            )
            found_names = set()
            for device_obj in nb_devices:
                name = device_obj.name
                site_name = device_obj.site.name
                lookup_cache[("device_object", name)] = device_obj
                lookup_cache[("device", name)] = device_obj.id
                lookup_cache[("site", site_name)] = device_obj.site.id
                found_names.add(name)
            for name in device_names:
                if name not in found_names:
                    lookup_cache[("device_object", name)] = None
            job.event(
                f"pre-seeded BGP device lookup cache with {len(nb_devices)} NetBox device object(s)"
            )

        if asn_values:
            nb_asns = bulk_filter(nb.ipam.asns, asn=list(asn_values), fields="id,asn")
            for asn_obj in nb_asns:
                lookup_cache[("asn", int(asn_obj.asn))] = asn_obj.id
            job.event(
                f"pre-seeded BGP ASN lookup cache with {len(nb_asns)} NetBox ASN object(s)"
            )

        if vrf_values:
            nb_vrfs = bulk_filter(nb.ipam.vrfs, name=list(vrf_values), fields="id,name")
            for vrf_obj in nb_vrfs:
                lookup_cache[("vrf", vrf_obj.name)] = vrf_obj.id
            job.event(
                f"pre-seeded BGP VRF lookup cache with {len(nb_vrfs)} NetBox VRF object(s)"
            )
    except Exception as exc:
        msg = f"failed to pre-seed BGP lookup cache: {exc}"
        job.event(msg, severity="WARNING")
        log.warning(f"{worker_name} - {msg}")


def cache_bgp_custom_field_definitions(
    nb: Any, lookup_cache: dict, bulk_filter: Any
) -> None:
    """Cache BGP session object and multiobject custom-field definitions.

    Reuse definitions supplied by design deployments. Otherwise, fetch them
    once and store them in the task's shared lookup cache.
    """
    custom_fields = lookup_cache.setdefault("custom_fields", {})
    if "netbox_bgp.bgpsession" in custom_fields:
        return
    definitions = {"object": [], "multiobject": []}
    custom_fields["netbox_bgp.bgpsession"] = definitions
    for field in bulk_filter(
        nb.extras.custom_fields,
        object_type="netbox_bgp.bgpsession",
        type=["object", "multiobject"],
    ):
        definitions[field.type.value].append(field)


class NetboxBgpPeeringsTasks:

    @Task(
        input=GetBgpPeeringsInput,
        output=GetBgpPeeringsResult,
        fastapi={"methods": ["GET"], "schema": NetboxFastApiArgs.model_json_schema()},
        mcp={
            "annotations": {
                "title": "Get BGP Peerings",
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def get_bgp_peerings(
        self,
        job: Job,
        instance: Union[None, str] = None,
        devices: Union[None, list] = None,
        cache: Union[None, bool, str] = None,
        branch: Union[None, str] = None,
    ) -> Result:
        """
        Retrieve device BGP peerings from NetBox using REST API.

        Args:
            job: NorFab Job object containing relevant metadata
            instance (str, optional): NetBox instance name.
            devices (list, optional): List of devices to retrieve BGP peerings for.
            branch (str, optional): NetBox branching plugin branch name.
            cache (Union[bool, str], optional): Cache usage options:

                - True: Use data stored in cache if it is up to date, refresh it otherwise.
                - False: Do not use cache and do not update cache.
                - refresh: Ignore data in cache and replace it with data fetched from NetBox.
                - force: Use data in cache without checking if it is up to date.

        Returns:
            dict: Dictionary keyed by device name with BGP peerings details.

        Example return data for single bgp peering - same data as returned by NetBox built-in REST
        API explorer:

        ```
        "fceos4-fceos5-eth105": {
            "comments": "",
            "created": "2026-04-08T10:29:13.404863Z",
            "custom_fields": {},
            "description": "BGP peering between fceos4 and fceos5 on eth105",
            "device": {
                "description": "",
                "display": "fceos4 (UUID-123451)",
                "id": 119,
                "name": "fceos4",
                "url": "http://netbox.lab:8000/api/dcim/devices/119/"
            },
            "display": "fceos4 (UUID-123451):fceos4-fceos5-eth105",
            "export_policies": [
                {
                    "description": "",
                    "display": "RPL1",
                    "id": 1,
                    "name": "RPL1",
                    "url": "http://netbox.lab:8000/api/plugins/bgp/routing-policy/1/"
                }
            ],
            "id": 7,
            "import_policies": [
                {
                    "description": "",
                    "display": "RPL1",
                    "id": 1,
                    "name": "RPL1",
                    "url": "http://netbox.lab:8000/api/plugins/bgp/routing-policy/1/"
                }
            ],
            "last_updated": "2026-04-18T21:39:38.947199Z",
            "local_address": {
                "address": "10.0.2.1/30",
                "description": "",
                "display": "10.0.2.1/30",
                "family": {
                    "label": "IPv4",
                    "value": 4
                },
                "id": 489,
                "url": "http://netbox.lab:8000/api/ipam/ip-addresses/489/"
            },
            "local_as": {
                "asn": 65100,
                "description": "BGP ASN for fceos4",
                "display": "AS65100",
                "id": 3,
                "url": "http://netbox.lab:8000/api/ipam/asns/3/"
            },
            "name": "fceos4-fceos5-eth105",
            "peer_group": {
                "description": "Test BGP peer group 1 for standard peerings",
                "display": "TEST_BGP_PEER_GROUP_1",
                "id": 3,
                "name": "TEST_BGP_PEER_GROUP_1",
                "url": "http://netbox.lab:8000/api/plugins/bgp/bgppeergroup/3/"
            },
            "prefix_list_in": {
                "description": "",
                "display": "PFL1",
                "id": 1,
                "name": "PFL1",
                "url": "http://netbox.lab:8000/api/plugins/bgp/prefix-list/1/"
            },
            "prefix_list_out": {
                "description": "",
                "display": "PFL1",
                "id": 1,
                "name": "PFL1",
                "url": "http://netbox.lab:8000/api/plugins/bgp/prefix-list/1/"
            },
            "remote_address": {
                "address": "10.0.2.2/30",
                "description": "",
                "display": "10.0.2.2/30",
                "family": {
                    "label": "IPv4",
                    "value": 4
                },
                "id": 490,
                "url": "http://netbox.lab:8000/api/ipam/ip-addresses/490/"
            },
            "remote_as": {
                "asn": 65101,
                "description": "BGP ASN for fceos5",
                "display": "AS65101",
                "id": 4,
                "url": "http://netbox.lab:8000/api/ipam/asns/4/"
            },
            "site": {
                "description": "",
                "display": "SALTNORNIR-LAB",
                "id": 13,
                "name": "SALTNORNIR-LAB",
                "slug": "saltnornir-lab",
                "url": "http://netbox.lab:8000/api/dcim/sites/13/"
            },
            "status": {
                "label": "Active",
                "value": "active"
            },
            "tags": [],
            "tenant": {
                "description": "",
                "display": "SALTNORNIR",
                "id": 10,
                "name": "SALTNORNIR",
                "slug": "saltnornir",
                "url": "http://netbox.lab:8000/api/tenancy/tenants/10/"
            },
            "url": "http://netbox.lab:8000/api/plugins/bgp/bgpsession/7/",
            "virtualmachine": null
        }
        ```
        """
        instance = instance or self.default_instance
        devices = devices or []
        log.info(
            f"{self.name} - Get BGP peerings: Fetching BGP peerings for {len(devices)} device(s) from '{instance}' NetBox"
        )
        cache = self.cache_use if cache is None else cache
        if branch is not None:
            cache = False
        ret = Result(
            task=f"{self.name}:get_bgp_peerings",
            result={d: {} for d in devices},
            resources=[instance],
        )

        # Check if BGP plugin is installed
        if not self.has_plugin("netbox_bgp", instance, strict=True):
            ret.errors.append(f"{instance} NetBox instance has no BGP Plugin installed")
            ret.failed = True
            return ret

        self.cache.expire()

        # Get device details to collect device IDs
        devices_result = self.get_devices(
            job=job, devices=devices, instance=instance, cache=False, branch=branch
        )
        if devices_result.errors:
            ret.errors.append(
                f"Failed to retrieve device details: {devices_result.errors}"
            )
            return ret

        nb = self._get_pynetbox(instance, branch=branch, job=job)

        for device_name in devices:
            # Skip devices not found in NetBox
            if device_name not in devices_result.result:
                msg = f"Device '{device_name}' not found in NetBox"
                job.event(msg, resource=instance, severity="WARNING")
                log.warning(msg)
                ret.errors.append(msg)
                continue

            device_id = devices_result.result[device_name]["id"]
            cache_key = f"get_bgp_peerings::{device_name}"
            cached_data = self.cache.get(cache_key)

            # Mode: force with cached data - use cache directly
            if cache == "force" and cached_data is not None:
                ret.result[device_name] = cached_data
                job.event(
                    f"using cached BGP peerings for '{device_name}' (forced)",
                    resource=instance,
                )
                continue

            # Fetch complete sessions when caching is disabled or needs refreshing.
            if cache is False or cache == "refresh" or cached_data is None:
                if cache == "refresh" and cached_data is not None:
                    self.cache.delete(cache_key, retry=True)
                for session in self.bulk_filter(
                    nb.plugins.bgp.session, device_id=device_id
                ):
                    if session.name in ret.result[device_name]:
                        msg = (
                            f"duplicate BGP session name '{session.name}' found on device "
                            f"'{device_name}'; skipping duplicate"
                        )
                        job.event(msg, resource=device_name, severity="ERROR")
                        log.error(f"{self.name} - {msg}")
                        ret.errors.append(msg)
                        continue
                    ret.result[device_name][session.name] = dict(session)
                if cache is False:
                    msg = f"retrieved {len(ret.result[device_name])} BGP session(s) for '{device_name}'"
                else:
                    self.cache.set(
                        cache_key, ret.result[device_name], expire=self.cache_ttl
                    )
                    msg = f"fetched and cached {len(ret.result[device_name])} BGP session(s) for '{device_name}'"
                job.event(msg, resource=instance)
                continue

            # Mode: cache=True with cached data - smart update (only fetch changed sessions)
            ret.result[device_name] = dict(cached_data)
            job.event(
                f"retrieved {len(cached_data)} BGP session(s) from cache for '{device_name}'",
                resource=instance,
            )

            # Fetch brief session info to compare timestamps
            brief_sessions = self.bulk_filter(
                nb.plugins.bgp.session,
                device_id=device_id,
                fields="id,last_updated,name",
            )
            seen_session_names = set()
            for session in brief_sessions:
                if session.name in seen_session_names:
                    msg = (
                        f"duplicate BGP session name '{session.name}' found on device "
                        f"'{device_name}'; skipping duplicate"
                    )
                    job.event(msg, resource=device_name, severity="ERROR")
                    log.error(f"{self.name} - {msg}")
                    ret.errors.append(msg)
                seen_session_names.add(session.name)
            netbox_sessions = {
                s.id: {"name": s.name, "last_updated": s.last_updated}
                for s in brief_sessions
            }

            # Build lookup maps
            cached_by_id = {s["id"]: name for name, s in cached_data.items()}
            session_ids_to_fetch = []
            sessions_to_remove = []

            # Find stale sessions (exist in both but timestamps differ) and deleted sessions
            for session_name, cached_session in cached_data.items():
                cached_id = cached_session["id"]
                if cached_id in netbox_sessions:
                    if (
                        cached_session["last_updated"]
                        != netbox_sessions[cached_id]["last_updated"]
                    ):
                        session_ids_to_fetch.append(cached_id)
                else:
                    sessions_to_remove.append(session_name)

            # Find new sessions in NetBox not in cache
            for nb_id in netbox_sessions:
                if nb_id not in cached_by_id:
                    session_ids_to_fetch.append(nb_id)

            # Remove deleted sessions
            for session_name in sessions_to_remove:
                ret.result[device_name].pop(session_name, None)
                log.info(
                    f"removed deleted session '{session_name}' from cache for '{device_name}'"
                )

            # Fetch updated/new sessions
            if session_ids_to_fetch:
                job.event(
                    f"fetching {len(session_ids_to_fetch)} updated BGP session(s) for '{device_name}'",
                    resource=instance,
                )
                for session in self.bulk_filter(
                    nb.plugins.bgp.session, id=session_ids_to_fetch
                ):
                    existing_session = ret.result[device_name].get(session.name)
                    if existing_session and existing_session["id"] != session.id:
                        continue
                    ret.result[device_name][session.name] = dict(session)

            # Update cache if any changes occurred
            if session_ids_to_fetch or sessions_to_remove:
                self.cache.set(
                    cache_key, ret.result[device_name], expire=self.cache_ttl
                )
                job.event(f"updated cache for '{device_name}'", resource=instance)
            else:
                job.event(
                    f"using cache, it is up to date for '{device_name}'",
                    resource=instance,
                )

        return ret

    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=CreateBgpPeeringInput,
        output=CreateBgpPeeringResult,
        mcp={
            "annotations": {
                "title": "Create BGP Peering",
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": False,
                "openWorldHint": True,
            }
        },
    )
    def create_bgp_peering(
        self,
        job: Job,
        instance: Union[None, str] = None,
        batch_size: int = 1000,
        # single-session mode
        name: Union[None, str] = None,
        device: Union[None, str] = None,
        local_address: Union[None, str] = None,
        remote_address: Union[None, str] = None,
        local_as: Union[None, int] = None,
        remote_as: Union[None, int] = None,
        status: str = "active",
        description: Union[None, str] = None,
        vrf: Union[None, str] = None,
        peer_group: Union[None, str] = None,
        import_policies: Union[None, list] = None,
        export_policies: Union[None, list] = None,
        prefix_list_in: Union[None, str] = None,
        prefix_list_out: Union[None, str] = None,
        tags: Union[None, list] = None,
        custom_fields: Union[None, dict] = None,
        # interface-driven resolution
        local_interface: Union[None, str] = None,
        local_as_query: Union[None, dict] = None,
        remote_as_query: Union[None, dict] = None,
        local_ip_query: Union[None, dict] = None,
        remote_ip_query: Union[None, dict] = None,
        name_template: Union[
            None, str
        ] = "{{device}}_{{vrf}}_{{remote_prefix or remote_address}}",
        # mirror session
        create_reverse: bool = True,
        # bulk mode
        bulk_create: Union[None, list] = None,
        # shared
        rir: Union[None, str] = None,
        message: Union[None, str] = None,
        branch: Union[None, str] = None,
        dry_run: bool = False,
        vrf_custom_field: str = "vrf",
        lookup_cache: Union[None, dict] = None,
        tenant: Union[None, str] = None,
    ) -> Result:
        """
        Create one or many BGP sessions in NetBox.

        Supports single-session mode (individual keyword arguments) and bulk mode
        (``bulk_create`` list of dicts).  IP addresses and ASNs are resolved from
        IPAM or created on demand.  When ``local_interface`` is provided the local
        address is resolved from IPAM. If ``remote_address`` is omitted, the
        remote address is derived from the first IP assigned to that interface
        matching the resolved local address's family, or the first IP overall
        when no local address is supplied. Derivation supports IPv4 /30 or /31
        and IPv6 /127 subnets. This uses subnet arithmetic
        and does not require a cable or remote interface recorded in NetBox.
        For example, ``10.0.0.1/30`` yields ``10.0.0.2``. Supplying only
        ``local_address`` without ``local_interface`` does not trigger derivation.
        Unless ``dry_run`` is enabled, a missing peer IP is created in IPAM
        using the most specific containing NetBox prefix's mask, or /32 for
        IPv4 and /128 for IPv6 if no containing prefix exists. The new IP is
        not assigned to a remote device or interface automatically.
        Existing sessions and repeated bulk
        entries are matched by device name, local IP and ASN, and remote IP and
        ASN values; names do not identify sessions.

        Args:
            job: NorFab Job object.
            instance (str, optional): NetBox instance name.
            name (str, optional): Session name. Derived from ``name_template`` when omitted.
            device (str, optional): Local device name. Required in single-session mode.
            local_address (str, optional): Local IP address string. Derived from ``local_interface`` when omitted.
            remote_address (str, optional): Remote IP address string. When omitted,
                derived from the first IP assigned to ``local_interface`` matching
                the resolved local address's family (or the first IP overall
                when no local address is supplied) for
                IPv4 /30 or /31 and IPv6 /127 subnets. An explicit value takes
                precedence over derivation.
            local_as (int, optional): Local AS number. Takes precedence over ``local_as_query``.
            remote_as (int, optional): Remote AS number. Takes precedence over ``remote_as_query``.
            status (str): Session status. Default ``'active'``.
            description (str, optional): Session description.
            tenant (str, optional): Existing tenant name for new sessions, including
                reverse sessions. Bulk entries specify their own tenant. NetBox
                rejects unknown tenant names. Existing sessions remain unchanged.
            vrf (str, optional): NetBox VRF name for a new session. The task
                resolves or creates the VRF and stores its object reference in
                ``custom_fields[vrf_custom_field]``. ``global`` and ``default``
                assign no VRF. If the custom field is missing, VRF assignment is
                skipped. Existing sessions are left unchanged.
            peer_group (str, optional): Peer group name (resolved or created).
            import_policies (list, optional): List of import routing-policy names.
            export_policies (list, optional): List of export routing-policy names.
            custom_fields (dict, optional): Custom-field values. Object and
                multiobject fields accept related object names or IDs when
                creating a session. Existing sessions are left unchanged.
            prefix_list_in (str, optional): Inbound prefix-list name.
            prefix_list_out (str, optional): Outbound prefix-list name.
            local_interface (str, optional): Local interface name or bracket-range pattern.
            local_as_query (dict, optional): Filters passed to ``nb.ipam.asns.get``
                to find the local ASN when ``local_as`` is omitted. The ``role``
                value is treated as a name and converted to a slug for filtering.
            remote_as_query (dict, optional): Filters passed to ``nb.ipam.asns.get``
                to find the remote ASN when ``remote_as`` is omitted. The ``role``
                value is treated as a name and converted to a slug for filtering.
            local_ip_query (dict, optional): Filters passed to
                ``nb.ipam.ip_addresses.get`` when ``local_address`` is omitted.
            remote_ip_query (dict, optional): Filters passed to
                ``nb.ipam.ip_addresses.get`` when ``remote_address`` is omitted.
                Filters may include literal device and interface names.
            name_template (str, optional): Jinja2 template string for session names.
                Default ``'{{device}}_{{vrf}}_{{remote_prefix or remote_address}}'``. When the
                session dictionary omits ``vrf``, the template uses ``default``;
                an explicit ``vrf=None`` renders as ``None``.
            create_reverse (bool): When ``True`` also create a mirror session on the
                remote device with local and remote IPs/ASNs swapped. Default ``True``.
            bulk_create (list, optional): List of session dicts for bulk creation.
                Each entry can supply its own ASN and IP address queries or use
                ``remote_prefix`` for the remote endpoint. A missing prefix is
                created in global IPAM. Prefix sessions have no reverse session.
            rir (str, optional): RIR name used when auto-creating ASNs.
            message (str, optional): Changelog message recorded on every NetBox write.
            branch (str, optional): NetBox branching plugin branch name.
            dry_run (bool): When ``True`` return session names without writing.
            vrf_custom_field (str): Name of the BGP session custom field that stores
                the VRF object reference.  The custom field must be of type Object in
                NetBox pointing to the VRF content-type.  The value is always a single
                VRF object reference written into ``custom_fields[vrf_custom_field]``.
                Default ``'vrf'`` means ``custom_fields['vrf']``.
            lookup_cache (dict, optional): Reusable NetBox lookup data. Object
                and multiobject custom-field definitions are cached under
                ``custom_fields['netbox_bgp.bgpsession']`` when supplied custom
                fields need resolution.

        Returns:
            Normal run::

                {"created": ["name1", ...], "exists": ["name2", ...]}

            Dry run::

                {"create": ["name1", ...], "exists": ["name2", ...]}
        """
        instance = instance or self.default_instance
        ret = Result(
            task=f"{self.name}:create_bgp_peering",
            result={},
            resources=[instance],
        )

        # Validate BGP plugin
        job.event(f"validating NetBox BGP plugin for '{instance}'")
        if not self.has_plugin("netbox_bgp", instance, strict=True):
            msg = f"'{instance}' NetBox instance has no BGP plugin installed"
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
            ret.failed = True
            return ret

        nb = self._get_pynetbox(instance, branch=branch, job=job)

        if message:
            job.event("setting NetBox changelog message for BGP session create")
            nb.http_session.headers["X-Changelog-Message"] = message

        lookup_cache = lookup_cache if lookup_cache is not None else {}
        name_template = (
            name_template or "{{device}}_{{vrf}}_{{remote_prefix or remote_address}}"
        )

        # Validate VRF custom field and RIR
        job.event("validating BGP session VRF custom field and RIR")
        vrf_custom_field = _resolve_vrf_custom_field(
            vrf_custom_field, nb, job, self.name
        )
        rir_id = _resolve_rir_id(rir, nb, job, self.name, lookup_cache)

        # Build initial bgp_sessions list
        bgp_sessions = bulk_create or [
            {
                "name": name,
                "device": device,
                "local_address": local_address,
                "remote_address": remote_address,
                "local_as": local_as,
                "remote_as": remote_as,
                "local_as_query": local_as_query,
                "remote_as_query": remote_as_query,
                "local_ip_query": local_ip_query,
                "remote_ip_query": remote_ip_query,
                "status": status,
                "description": description,
                "vrf": vrf,
                "tenant": tenant,
                "peer_group": peer_group,
                "import_policies": import_policies,
                "export_policies": export_policies,
                "prefix_list_in": prefix_list_in,
                "prefix_list_out": prefix_list_out,
                "custom_fields": custom_fields,
                "local_interface": local_interface,
            }
        ]
        job.event(
            f"preparing {len(bgp_sessions)} BGP session create request(s), dry_run={dry_run}"
        )

        # Step 5a: Resolve interfaces, IPs, and discover remote devices for every
        # bgp_session in one pass.  Range expansion turns one bgp_session into many when a bracket
        # pattern is used in local_interface.
        job.event("resolving BGP session interface and peer details")
        base_bgp_sessions = []

        for bgp_session in bgp_sessions:
            bgp_session = dict(bgp_session)
            bgp_session.setdefault("remote_address", None)
            bgp_session_device = bgp_session["device"]
            bgp_session_local_interface = bgp_session.get("local_interface")
            prefix_network = None
            if bgp_session.get("remote_prefix"):
                prefix_network = ipaddress.ip_network(
                    bgp_session["remote_prefix"], strict=False
                )
                bgp_session["remote_prefix"] = str(prefix_network)

            # Query addresses before interface and name resolution. Explicit
            # addresses take precedence over queries.
            query_failed = False
            for side in ("local", "remote"):
                address_field = f"{side}_address"
                query_field = f"{side}_ip_query"
                query = bgp_session.get(query_field)
                if bgp_session.get(address_field) is not None or query is None:
                    continue
                try:
                    ip_obj = nb.ipam.ip_addresses.get(**query)
                except ValueError as exc:
                    ip_obj = None
                    msg = f"{query_field} failed for '{bgp_session_device}': {exc}"
                else:
                    msg = (
                        f"{query_field} found no IP for '{bgp_session_device}': "
                        f"{query}"
                    )
                if ip_obj is None:
                    job.event(msg, severity="ERROR")
                    log.error(f"{self.name} - {msg}")
                    ret.errors.append(msg)
                    query_failed = True
                    break
                bgp_session[address_field] = ip_obj.address.split("/")[0]
            if query_failed:
                continue

            if bgp_session_local_interface:
                local_address = bgp_session.get("local_address")
                family = None
                if local_address and not bgp_session["remote_address"]:
                    family = ipaddress.ip_interface(local_address).version
                elif prefix_network:
                    family = prefix_network.version

                # Expand bracket-range pattern e.g. "Ethernet[1-4]/1.101"
                intf_names = expand_alphanumeric_range(bgp_session_local_interface)

                # Batch fetch interfaces and their IPs in two calls instead of 2N
                intf_by_name = {
                    i.name: i
                    for i in self.bulk_filter(
                        endpoint=nb.dcim.interfaces,
                        name=intf_names,
                        device=bgp_session_device,
                        fields="id,name",
                    )
                }
                found_intf_ids = [i.id for i in intf_by_name.values()]
                ips_by_intf_id: Dict[int, list] = {}
                if found_intf_ids:
                    for _ip in self.bulk_filter(
                        endpoint=nb.ipam.ip_addresses,
                        interface_id=found_intf_ids,
                        fields="id,address,assigned_object_id",
                    ):
                        ips_by_intf_id.setdefault(_ip.assigned_object_id, []).append(
                            _ip
                        )

                for intf_name in intf_names:
                    intf = intf_by_name.get(intf_name)
                    if not intf:
                        msg = f"interface '{intf_name}' not found on device '{bgp_session_device}'"
                        job.event(msg, severity="WARNING")
                        log.warning(f"{self.name} - {msg}")
                        ret.errors.append(msg)
                        continue

                    ip_list = ips_by_intf_id.get(intf.id, [])
                    if family:
                        ip_list = [
                            ip
                            for ip in ip_list
                            if ipaddress.ip_interface(ip.address).version == family
                        ]
                    if not ip_list:
                        msg = f"no IP address assigned to interface '{intf_name}' on '{bgp_session_device}'"
                        if local_address:
                            msg += f" matching the family of local address '{local_address}'"
                        elif prefix_network:
                            msg += f" matching the family of remote prefix '{prefix_network}'"
                        job.event(msg, severity="WARNING")
                        log.warning(f"{self.name} - {msg}")
                        ret.errors.append(msg)
                        continue

                    ip_cidr = ip_list[0].address  # e.g. "10.0.0.1/31"
                    local_addr = local_address or ip_cidr.split("/")[0]

                    remote_address = bgp_session["remote_address"]
                    if not (remote_address or prefix_network):
                        remote_address = get_p2p_peer_ip(ip_cidr)
                        if not remote_address:
                            msg = (
                                f"remote_address not provided and could not derive peer IP "
                                f"from interface '{intf_name}' address '{ip_cidr}' on "
                                f"device '{bgp_session_device}'"
                            )
                            job.event(msg, severity="ERROR")
                            log.error(f"{self.name} - {msg}")
                            ret.errors.append(msg)
                            continue

                    new_bgp_session = dict(bgp_session)
                    new_bgp_session["device"] = bgp_session_device
                    new_bgp_session["local_address"] = local_addr
                    new_bgp_session["remote_address"] = remote_address
                    new_bgp_session.setdefault("remote_device", None)
                    base_bgp_sessions.append(new_bgp_session)
            else:
                bgp_session_copy = dict(bgp_session)
                bgp_session_copy.setdefault("remote_device", None)
                base_bgp_sessions.append(bgp_session_copy)

        preseed_bgp_lookup_cache(
            nb, base_bgp_sessions, lookup_cache, job, self.bulk_filter, self.name
        )

        reverse_sessions = []
        if create_reverse:
            for bgp_session in base_bgp_sessions:
                if bgp_session.get("remote_prefix"):
                    continue
                remote_device = bgp_session.get(
                    "remote_device"
                ) or _remote_device_from_ip(
                    _cached_bgp_ip_object(bgp_session["remote_address"], lookup_cache)
                )
                if not remote_device:
                    session_label = (
                        bgp_session.get("name")
                        or bgp_session.get("remote_address")
                        or "unknown"
                    )
                    msg = (
                        "failed to resolve reverse session remote device name for "
                        f"'{session_label}'"
                    )
                    job.event(msg, severity="ERROR")
                    log.error(f"{self.name} - {msg}")
                    ret.errors.append(msg)
                    continue
                mirror_session = dict(bgp_session)
                mirror_session["device"] = remote_device
                mirror_session["local_address"] = bgp_session["remote_address"]
                mirror_session["remote_address"] = bgp_session["local_address"]
                mirror_session["local_as"] = bgp_session.get("remote_as")
                mirror_session["remote_as"] = bgp_session.get("local_as")
                mirror_session["local_as_query"] = bgp_session.get("remote_as_query")
                mirror_session["remote_as_query"] = bgp_session.get("local_as_query")
                mirror_session["local_ip_query"] = bgp_session.get("remote_ip_query")
                mirror_session["remote_ip_query"] = bgp_session.get("local_ip_query")
                mirror_session["remote_device"] = bgp_session["device"]
                mirror_session["local_interface"] = None
                mirror_session["name"] = None
                reverse_sessions.append(mirror_session)
        bgp_sessions = base_bgp_sessions + reverse_sessions

        all_device_names = {
            name: _cached_bgp_device_info(name, lookup_cache)
            for bgp_session in bgp_sessions
            for name in (
                bgp_session["device"],
                bgp_session.get("remote_device"),
            )
            if name
        }
        job.event(f"resolved {len(bgp_sessions)} BGP session create candidate(s)")

        # Step 5c: Pre-fetch existing sessions for idempotency (single API call)
        existing_sessions = set()
        existing_device_names = [
            name for name, info in all_device_names.items() if info
        ]
        if existing_device_names:
            job.event(
                f"checking existing BGP sessions on {len(existing_device_names)} device(s)"
            )
            try:
                existing = self.bulk_filter(
                    nb.plugins.bgp.session,
                    device=existing_device_names,
                    fields="device,local_address,local_as,remote_address,remote_prefix,remote_as",
                )
                for session in existing:
                    session_data = dict(session)
                    existing_sessions.add(
                        bgp_session_identity(
                            session_data["device"]["name"],
                            {
                                "local_address": session_data["local_address"][
                                    "address"
                                ],
                                "local_as": session_data["local_as"]["asn"],
                                "remote_address": (
                                    session_data.get("remote_address") or {}
                                ).get("address"),
                                "remote_prefix": (
                                    session_data.get("remote_prefix") or {}
                                ).get("prefix"),
                                "remote_as": session_data["remote_as"]["asn"],
                            },
                        )
                    )
                job.event(f"found {len(existing_sessions)} existing BGP session(s)")
            except Exception as exc:
                msg = (
                    f"could not pre-fetch BGP sessions for {existing_device_names}: "
                    f"{exc}"
                )
                job.event(msg, severity="ERROR")
                log.error(f"{self.name} - {msg}")
                ret.errors.append(msg)
                ret.failed = True
                return ret

        # Step 6: Process each resolved bgp_session
        if dry_run is True:
            ret.dry_run = True
            result = {"create": [], "exists": []}
        else:
            result = {"created": [], "exists": []}

        payloads = []
        if any(session.get("custom_fields") is not None for session in bgp_sessions):
            cache_bgp_custom_field_definitions(nb, lookup_cache, self.bulk_filter)

        job.event("building BGP session create payloads")
        for bgp_session in bgp_sessions:
            bgp_session_device = bgp_session.get("device")
            bgp_session_local_address = bgp_session.get("local_address")
            remote_address = bgp_session["remote_address"]
            remote_prefix = bgp_session.get("remote_prefix")
            bgp_session_local_as = bgp_session.get("local_as")
            bgp_session_remote_as = bgp_session.get("remote_as")

            # Determine session name
            sname = bgp_session.get("name")
            if not sname:
                try:
                    sname = render_bgp_session_name(
                        name_template, bgp_session, lookup_cache
                    )
                except Exception as exc:
                    msg = (
                        f"failed to render name_template '{name_template}' for session "
                        f"'{bgp_session.get('name')}' on '{bgp_session_device}': {exc}"
                    )
                    job.event(msg, severity="ERROR")
                    ret.errors.append(msg)
                    log.error(f"{self.name} - {msg}")
                    continue
                bgp_session["name"] = sname

            # Explicit ASN numbers win; otherwise query NetBox for each side.
            resolved_asns = {
                "local": bgp_session_local_as,
                "remote": bgp_session_remote_as,
            }
            query_failed = False
            for side in ("local", "remote"):
                query_field = f"{side}_as_query"
                query = bgp_session.get(query_field)
                if resolved_asns[side] is not None or query is None:
                    continue
                try:
                    if "role" in query:
                        query["role"] = slugify(query["role"])
                    asn_obj = nb.ipam.asns.get(**query)
                except ValueError as exc:
                    asn_obj = None
                    msg = f"{query_field} failed for '{sname}': {exc}"
                else:
                    msg = f"{query_field} found no ASN for '{sname}': {query}"
                # NetBox may reject ambiguous filters or return no matching ASN.
                if asn_obj is None:
                    job.event(msg, severity="ERROR")
                    log.error(f"{self.name} - {msg}")
                    ret.errors.append(msg)
                    query_failed = True
                    break
                resolved_asns[side] = asn_obj.asn
            if query_failed:
                continue
            bgp_session_local_as = resolved_asns["local"]
            bgp_session_remote_as = resolved_asns["remote"]

            # Resolve device ID and site ID (step 6f)
            dev_info = all_device_names.get(bgp_session_device)
            if not dev_info:
                msg = (
                    f"device '{bgp_session_device}' not found in NetBox, "
                    f"skipping '{sname}'"
                )
                job.event(msg, severity="WARNING")
                log.warning(f"{self.name} - {msg}")
                ret.errors.append(msg)
                continue

            device_id = dev_info["id"]
            site_id = dev_info["site_id"]
            identity = bgp_session_identity(
                bgp_session_device,
                {
                    **bgp_session,
                    "local_as": bgp_session_local_as,
                    "remote_as": bgp_session_remote_as,
                },
            )
            if identity in existing_sessions:
                result["exists"].append(sname)
                continue
            if dry_run:
                existing_sessions.add(identity)
                result["create"].append(sname)
                continue

            local_ip_id = lookup_cache.get(("bgp_local_ip", identity)) or resolve_ip(
                bgp_session_local_address, nb, job, ret, self.name, lookup_cache
            )
            local_as_id = resolve_asn(
                bgp_session_local_as, nb, rir_id, job, ret, self.name, lookup_cache
            )
            remote_as_id = resolve_asn(
                bgp_session_remote_as, nb, rir_id, job, ret, self.name, lookup_cache
            )

            resolution_errors = []
            if not local_ip_id:
                resolution_errors.append(f"local IP '{bgp_session_local_address}'")
            if not local_as_id:
                resolution_errors.append(f"local ASN '{bgp_session_local_as}'")
            if not remote_as_id:
                resolution_errors.append(f"remote ASN '{bgp_session_remote_as}'")
            if resolution_errors:
                msg = f"skipping '{sname}': could not resolve {', '.join(resolution_errors)}"
                job.event(msg, severity="WARNING")
                log.warning(f"{self.name} - {msg}")
                ret.errors.append(msg)
                continue

            if remote_prefix:
                remote_id = resolve_prefix(
                    remote_prefix, nb, job, ret, self.name, sname, lookup_cache
                )
            else:
                remote_id = resolve_ip(
                    remote_address, nb, job, ret, self.name, lookup_cache
                )
            if not remote_id:
                continue

            existing_sessions.add(identity)
            addr_family = get_addr_family(bgp_session_local_address)

            payload = {
                "name": sname,
                "description": bgp_session.get("description") or "",
                "device": device_id,
                "local_address": local_ip_id,
                "local_as": local_as_id,
                "remote_as": remote_as_id,
                "status": bgp_session.get("status", "active"),
                "site": site_id,
            }
            payload["remote_prefix" if remote_prefix else "remote_address"] = remote_id
            if bgp_session.get("tenant") is not None:
                payload["tenant"] = {"name": bgp_session["tenant"]}
            if bgp_session.get("custom_fields") is not None:
                payload["custom_fields"] = dict(bgp_session["custom_fields"])
            if "tags" in bgp_session:
                payload["tags"] = merge_array_values(
                    [], bgp_session["tags"], attribute="name"
                )

            # Optional fields (step 6h)
            # Tags are already converted to NetBox name references in payload.
            resolved_fields = resolve_bgp_session_payload_fields(
                {
                    k: bgp_session[k]
                    for k in (
                        "vrf",
                        "peer_group",
                        "import_policies",
                        "export_policies",
                        "prefix_list_in",
                        "prefix_list_out",
                        "custom_fields",
                    )
                    if bgp_session.get(k)
                },
                nb,
                rir_id,
                job,
                ret,
                self.name,
                addr_family,
                lookup_cache=lookup_cache,
                vrf_custom_field=vrf_custom_field,
            )
            if "custom_fields" in resolved_fields:
                payload.setdefault("custom_fields", {}).update(
                    resolved_fields.pop("custom_fields")
                )
            payload.update(resolved_fields)
            if bgp_session.get("custom_fields") is not None:
                # Resolve names after VRF resolution adds its object reference.
                _, payload["custom_fields"] = merge_resolved_custom_fields(
                    self,
                    nb,
                    None,
                    payload["custom_fields"],
                    lookup_cache["custom_fields"]["netbox_bgp.bgpsession"]["object"],
                    lookup_cache["custom_fields"]["netbox_bgp.bgpsession"][
                        "multiobject"
                    ],
                )

            payloads.append(payload)
        if dry_run is True:
            job.event(
                f"dry-run: {len(result['create'])} BGP session(s) would be created, "
                f"{len(result['exists'])} already exist"
            )
            ret.result = result
            job.event("BGP session create task complete")
            return ret
        job.event(
            f"prepared {len(payloads)} BGP session create payload(s), "
            f"{len(result['exists'])} already exist"
        )

        # Bulk create (step 7)
        if payloads:
            job.event(f"creating {len(payloads)} BGP session(s)")
            total_batches = (len(payloads) + batch_size - 1) // batch_size
            for batch_start in range(0, len(payloads), batch_size):
                batch = payloads[batch_start : batch_start + batch_size]
                batch_number = batch_start // batch_size + 1
                msg = f"creating BGP session batch {batch_number}/{total_batches} ({len(batch)} session(s))"
                job.event(msg)
                log.info(msg)
                try:
                    nb.plugins.bgp.session.create(batch)
                except Exception as exc:
                    msg = f"failed to create BGP session batch {batch_number}/{total_batches}: {exc}"
                    job.event(msg, severity="ERROR")
                    ret.errors.append(msg)
                    ret.failed = True
                    ret.result = result
                    log.error(f"{self.name} - {msg}")
                    return ret
                result["created"].extend(payload["name"] for payload in batch)
            msg = f"created {len(payloads)} BGP session(s)"
            job.event(msg)
            log.info(f"{self.name} - {msg}")
        else:
            job.event("no BGP sessions to create")

        ret.result = result
        job.event("BGP session create task complete")
        return ret

    @Task(
        fastapi={"methods": ["PATCH"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=UpdateBgpPeeringInput,
        output=UpdateBgpPeeringResult,
        mcp={
            "annotations": {
                "title": "Update BGP Peering",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def update_bgp_peering(
        self,
        job: Job,
        batch_size: int = 1000,
        # single-session mode
        name: Union[None, str] = None,
        description: Union[None, str] = None,
        status: Union[None, str] = None,
        local_address: Union[None, str] = None,
        remote_address: Union[None, str] = None,
        local_as: Union[None, int] = None,
        remote_as: Union[None, int] = None,
        vrf: Union[None, str] = None,
        peer_group: Union[None, str] = None,
        import_policies: Union[None, list] = None,
        export_policies: Union[None, list] = None,
        prefix_list_in: Union[None, str] = None,
        prefix_list_out: Union[None, str] = None,
        tags: Union[None, list] = None,
        custom_fields: Union[None, dict] = None,
        # bulk mode
        bulk_update: Union[None, list] = None,
        # shared
        rir: Union[None, str] = None,
        message: Union[None, str] = None,
        branch: Union[None, str] = None,
        dry_run: bool = False,
        instance: Union[None, str] = None,
        vrf_custom_field: str = "vrf",
        lookup_cache: Union[None, dict] = None,
    ) -> Result:
        """
        Update one or many existing BGP sessions in NetBox.

        Supports single-session mode (``name`` plus field kwargs) and bulk mode
        (``bulk_update`` list of dicts).  Only non-None fields are updated.
        Idempotency is enforced: sessions with no effective changes are reported in
        ``in_sync`` and no write is performed.

        Args:
            job: NorFab Job object.
            instance (str, optional): NetBox instance name.
            name (str, optional): Existing session name. Required in single-session mode.
            description (str, optional): New description value.
            status (str, optional): New status value.
            local_address (str, optional): New local IP address string.
            remote_address (str, optional): New remote IP address string.
            local_as (str, optional): New local AS number string.
            remote_as (str, optional): New remote AS number string.
            vrf (str, optional): New VRF name.
            peer_group (str, optional): New peer group name.
            import_policies (list, optional): New list of import routing-policy names.
            export_policies (list, optional): New list of export routing-policy names.
            prefix_list_in (str, optional): Inbound prefix-list name.
            prefix_list_out (str, optional): Outbound prefix-list name.
            tags (list, optional): Tag names to add to the session.
            custom_fields (dict, optional): Custom fields to update. Array values
                add missing members; object references accept names or IDs.
            bulk_update (list, optional): List of session update dicts for bulk mode.
                Each entry selects an existing session by ``id`` or ``name``;
                ``id`` takes precedence. Use ``new_name`` to rename it.
            rir (str, optional): RIR name used when auto-creating ASNs.
            message (str, optional): Changelog message recorded on every NetBox write.
            branch (str, optional): NetBox branching plugin branch name.
            dry_run (bool): When ``True`` return diff without writing.
            vrf_custom_field (str): Name of the BGP session custom field that stores
                the VRF object reference.  The custom field must be of type Object in
                NetBox pointing to the VRF content-type.  The value is always a single
                VRF object reference read from and written into
                ``custom_fields[vrf_custom_field]``.  Default ``'vrf'`` means
                ``custom_fields['vrf']``.

        Returns:
            Normal run::

                {"updated": ["name1", ...], "in_sync": ["name2", ...]}

            Dry run::

                {
                    "update": [{"name": "name1", "diff": {...}}, ...],
                    "in_sync": ["name2", ...],
                }
        """
        instance = instance or self.default_instance
        ret = Result(
            task=f"{self.name}:update_bgp_peering",
            result={},
            resources=[instance],
        )

        # Validate BGP plugin
        job.event(f"validating NetBox BGP plugin for '{instance}'")
        if not self.has_plugin("netbox_bgp", instance, strict=True):
            msg = f"'{instance}' NetBox instance has no BGP plugin installed"
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
            ret.failed = True
            return ret

        nb = self._get_pynetbox(instance, branch=branch, job=job)

        if message:
            job.event("setting NetBox changelog message for BGP session update")
            nb.http_session.headers["X-Changelog-Message"] = message

        lookup_cache = lookup_cache if lookup_cache is not None else {}

        # Validate VRF custom field and RIR
        job.event("validating BGP session VRF custom field and RIR")
        vrf_custom_field = _resolve_vrf_custom_field(
            vrf_custom_field, nb, job, self.name
        )
        rir_id = _resolve_rir_id(rir, nb, job, self.name, lookup_cache)

        # Build list of sessions to update
        if bulk_update is not None:
            bgp_sessions = bulk_update
        else:
            _single_fields = (
                "description",
                "status",
                "local_address",
                "remote_address",
                "local_as",
                "remote_as",
                "vrf",
                "peer_group",
                "import_policies",
                "export_policies",
                "prefix_list_in",
                "prefix_list_out",
                "tags",
                "custom_fields",
            )
            bgp_session = {
                k: v
                for k, v in locals().items()
                if k in _single_fields and v is not None
            }
            bgp_sessions = [{"name": name, **bgp_session}]
        job.event(
            f"preparing {len(bgp_sessions)} BGP session update request(s), dry_run={dry_run}"
        )

        result = {"updated": [], "in_sync": []}
        if dry_run is True:
            ret.dry_run = True
            result = {"update": [], "in_sync": []}

        # Fetch sessions by ID when available, otherwise by name.
        session_ids = []
        session_names = []
        for session in bgp_sessions:
            if session.get("id") is not None:
                session_ids.append(session["id"])
            else:
                session_names.append(session["name"])
        job.event(f"fetching {len(bgp_sessions)} BGP session(s) from NetBox")
        session_fields = "id,name,description,status,local_address,remote_address,remote_prefix,local_as,remote_as,custom_fields,tags,peer_group,import_policies,export_policies,prefix_list_in,prefix_list_out"
        nb_sessions_raw = []
        if session_ids:
            nb_sessions_raw.extend(
                self.bulk_filter(
                    nb.plugins.bgp.session, id=session_ids, fields=session_fields
                )
            )
        if session_names:
            nb_sessions_raw.extend(
                self.bulk_filter(
                    nb.plugins.bgp.session, name=session_names, fields=session_fields
                )
            )
        normalised_nb = {
            s.id: normalise_nb_bgp_session(dict(s), vrf_custom_field=vrf_custom_field)
            for s in nb_sessions_raw
        }
        nb_sessions_by_id = {session.id: session for session in nb_sessions_raw}
        ids_by_name = {
            session.name: session.id for session in nb_sessions_raw if session.name
        }
        if any(session.get("custom_fields") is not None for session in bgp_sessions):
            cache_bgp_custom_field_definitions(nb, lookup_cache, self.bulk_filter)
        job.event(f"retrieved {len(normalised_nb)} BGP session(s) from NetBox")

        # Build updates dictionary by NetBox ID
        job.event("normalising BGP session update data")
        normalised_updates = {}
        selected_by_id = set(session_ids)
        for bgp_session in bgp_sessions:
            session_id = bgp_session.get("id") or ids_by_name.get(
                bgp_session.get("name")
            )
            label = bgp_session.get("name") or session_id
            # Report sessions not found in NetBox
            if session_id not in normalised_nb:
                msg = f"BGP session '{label}' not found in NetBox, skipping update"
                job.event(msg, severity="ERROR")
                log.error(f"{self.name} - {msg}")
                ret.errors.append(msg)
                continue
            # Normalise policies to list
            for field in ("import_policies", "export_policies"):
                if isinstance(bgp_session.get(field), str):
                    bgp_session[field] = [bgp_session[field]]
            update = {
                k: v for k, v in bgp_session.items() if k not in ("new_name", "id")
            }
            update["name"] = (
                bgp_session["new_name"]
                if bgp_session.get("new_name") is not None
                else normalised_nb[session_id]["name"]
            )
            normalised_updates[session_id] = update
            for field in ("import_policies", "export_policies"):
                if field in update:
                    update[field] = sorted(update.get(field) or [])
            if "tags" in update:
                # Compare and write the complete additive tag list.
                normalised_nb[session_id]["tags"] = merge_array_values(
                    [], nb_sessions_by_id[session_id].tags, attribute="name"
                )
                update["tags"] = merge_array_values(
                    nb_sessions_by_id[session_id].tags,
                    update["tags"],
                    attribute="name",
                )
            if update.get("custom_fields") is not None:
                fields = lookup_cache["custom_fields"]["netbox_bgp.bgpsession"]
                current, merged = merge_resolved_custom_fields(
                    self,
                    nb,
                    nb_sessions_by_id[session_id],
                    update["custom_fields"],
                    fields["object"],
                    fields["multiobject"],
                )
                normalised_nb[session_id]["custom_fields"] = current
                update["custom_fields"] = merged

        # Compare complete dictionaries using make_diff; classify in_sync vs changed
        job.event("calculating BGP session update diff")
        sessions_diff = self.make_diff(
            {"_": normalised_updates},
            {"_": normalised_nb},
        )["_"]

        result["in_sync"].extend(
            (
                session_id
                if session_id in selected_by_id
                else normalised_nb[session_id]["name"]
            )
            for session_id in sessions_diff["in_sync"]
        )
        job.event(
            f"BGP session update diff complete: {len(sessions_diff['update'])} update, "
            f"{len(sessions_diff['in_sync'])} in sync"
        )

        if dry_run is True:
            job.event(
                "dry-run requested, returning BGP session update diff without changes"
            )
            result["update"] = [
                {
                    "name": normalised_nb[session_id]["name"],
                    **({"id": session_id} if session_id in selected_by_id else {}),
                    "diff": changes,
                }
                for session_id, changes in sessions_diff["update"].items()
            ]
            ret.result = result
            ret.dry_run = True
            job.event("BGP session update task complete")
            return ret

        # Build update payloads — iterate over diff to get only changed fields per session
        job.event("building BGP session update payloads")
        update_payloads = []
        for session_id, field_changes in sessions_diff["update"].items():
            nb_session = normalised_nb[session_id]
            addr_family = get_addr_family(nb_session["local_address"] or "0.0.0.0")
            payload = {"id": nb_session["id"]}
            payload.update(
                resolve_bgp_session_payload_fields(
                    {f: c["new_value"] for f, c in field_changes.items()},
                    nb,
                    rir_id,
                    job,
                    ret,
                    self.name,
                    addr_family,
                    lookup_cache=lookup_cache,
                    vrf_custom_field=vrf_custom_field,
                )
            )
            update_payloads.append((session_id, payload))
        job.event(f"prepared {len(update_payloads)} BGP session update payload(s)")

        # Bulk update
        if update_payloads:
            job.event(f"updating {len(update_payloads)} BGP session(s)")
            total_batches = (len(update_payloads) + batch_size - 1) // batch_size
            for batch_start in range(0, len(update_payloads), batch_size):
                batch = update_payloads[batch_start : batch_start + batch_size]
                batch_number = batch_start // batch_size + 1
                msg = f"updating BGP session batch {batch_number}/{total_batches} ({len(batch)} session(s))"
                job.event(msg)
                log.info(msg)
                try:
                    nb.plugins.bgp.session.update([payload for _, payload in batch])
                except Exception as exc:
                    msg = f"failed to update BGP session batch {batch_number}/{total_batches}: {exc}"
                    job.event(msg, severity="ERROR")
                    ret.errors.append(msg)
                    ret.failed = True
                    ret.result = result
                    log.error(f"{self.name} - {msg}")
                    return ret
                result["updated"].extend(
                    (
                        session_id
                        if session_id in selected_by_id
                        else normalised_nb[session_id]["name"]
                    )
                    for session_id, _ in batch
                )
            msg = f"updated {len(update_payloads)} BGP session(s)"
            job.event(msg)
            log.info(f"{self.name} - {msg}")
        else:
            job.event("no BGP sessions to update")

        ret.result = result
        job.event("BGP session update task complete")
        return ret

    @Task(
        fastapi={"methods": ["POST"], "schema": NetboxFastApiArgs.model_json_schema()},
        input=SyncBgpPeeringsInput,
        output=SyncBgpPeeringsResult,
        mcp={
            "annotations": {
                "title": "Sync BGP Peerings",
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            }
        },
    )
    def sync_bgp_peerings(
        self,
        job: Job,
        instance: Union[None, str] = None,
        devices: Union[None, list] = None,
        status: str = "active",
        dry_run: bool = False,
        with_approval: bool = False,
        process_deletions: bool = False,
        timeout: int = 600,
        branch: str = None,
        rir: str = None,
        message: str = None,
        name_template: str = "{{device}}_{{name}}",
        filter_by_remote_as: Union[None, List[int]] = None,
        filter_by_peer_group: Union[None, list] = None,
        filter_by_description: Union[None, str] = None,
        ignore_peer_ranges: Union[None, list] = None,
        vrf_custom_field: str = "vrf",
        preserve_description: Union[None, bool] = None,
        batch_size: int = 1000,
        **kwargs: object,
    ) -> Result:
        """
        Synchronize BGP sessions between live devices and NetBox.

        Collects BGP session data from devices via Nornir ``parse_ttp`` with
        ``get="bgp_neighbors"``, compares against existing NetBox BGP sessions and
        creates, updates, or (optionally) deletes sessions in NetBox accordingly.
        Matched sessions are updated by NetBox ID, including sessions with no name.
        Configured dynamic ranges use ``remote_prefix``. Sync ignores learned
        neighbors inside those ranges and creates missing prefixes in global IPAM.
        When TTP supplies a source interface instead of a local IP, sync uses
        the first IP of the range's address family on that NetBox interface.

        Args:
            job: NorFab Job object.
            instance (str, optional): NetBox instance name.
            devices (list, optional): List of device names to process.
            status (str): Status to assign to created/updated sessions when not ``established`` on device.
            dry_run (bool): If True, return diff report without writing to NetBox.
            with_approval (bool): Preview changes, ask for review, then apply them.
            process_deletions (bool): If True, delete NetBox sessions not found on device.
            timeout (int): Timeout in seconds for Nornir ``parse_ttp`` job.
            branch (str, optional): NetBox branching plugin branch name.
            rir (str, optional): RIR name to use when creating new ASNs in NetBox (e.g. ``RFC 1918``, ``ARIN``).
            message (str, optional): Changelog message recorded in NetBox for all create, update, and delete operations.
            name_template (str): Jinja2 template string for BGP session names written to NetBox.
                The template context includes the following values:

                - ``device`` — NetBox device object, rendered as device name by default
                - ``remote_device`` — NetBox remote device object resolved via remote_address or None
                - ``name`` — parsed session name - ``{vrf}_{remote_address}`` by default
                - ``description`` — session description
                - ``local_address`` — local IP address string (e.g. ``10.0.0.1``)
                - ``local_as`` — local AS number string (e.g. ``65100``)
                - ``remote_address`` — remote IP address or ``None`` for a configured range
                - ``remote_prefix`` — configured range CIDR or ``None``
                - ``remote_as`` — remote AS number string
                - ``vrf`` — VRF name or ``None``
                - ``state`` — device-reported state (e.g. ``established``)
                - ``peer_group`` — peer group name or ``None``

                Default: ``"{{device}}_{{name}}"``.
            filter_by_remote_as (list of int, optional): Only include sessions whose remote AS number
                matches one of the provided integer values. Applied to both NetBox and live device sessions.
            filter_by_peer_group (list, optional): Only include sessions whose peer group name matches
                one of the provided values. Applied to both NetBox and live device sessions.
            filter_by_description (str, optional): Only include sessions whose description matches
                this glob pattern (e.g. ``'*uplink*'``). Applied to both NetBox and live device sessions.
            ignore_peer_ranges (list, optional): provide prefixes to ignore BGP peers
            vrf_custom_field (str): Name of the BGP session custom field that stores
                the VRF object reference.  The custom field must be of type Object in
                NetBox pointing to the VRF content-type.  The value is always a single
                VRF object reference read from and written into
                ``custom_fields[vrf_custom_field]``.  Default ``'vrf'`` means
                ``custom_fields['vrf']``.
            preserve_description (bool, optional): Description preservation policy.
                ``None`` preserves NetBox text when the live description is empty,
                ``True`` always preserves NetBox text, and ``False`` always uses
                live text.
            batch_size (int): Maximum number of sessions per NetBox write batch.
            **kwargs: Nornir host filters (e.g. ``FC``, ``FL``, ``FB``).

        Returns:
            Normal run result keyed by device name::

                {
                    "<device>": {
                        "created": ["<session_name>", ...],
                        "updated": ["<session_name>", ...],
                        "deleted": ["<session_name>", ...],
                        "in_sync": ["<session_name>", ...],
                    }
                }

            Dry-run result keyed by device name::

                {
                    "<device>": {
                        "create": ["<session_name>", ...],
                        "delete": ["<session_name>", ...],
                        "update": {"<session_name>": {"<field>": {"old_value": ..., "new_value": ...}, ...}, ...},
                        "in_sync": ["<session_name>", ...],
                    }
                }

            Devices without a BGP neighbor parser are listed in
            ``resources_unsupported``. Deletions require a live reply from the device.
        """
        instance = instance or self.default_instance
        devices = devices or []
        ret = Result(
            task=f"{self.name}:sync_bgp_peerings",
            result=SyncActionSummaryMap().model_dump(),
            resources=[instance],
            dry_run=dry_run,
            diff={},
        )

        # Normalised session dicts keyed by device name -> BGP identity tuple -> field values
        normalised_nb = {}
        normalised_live = {}
        lookup_cache: dict = {}
        # handle ranges
        ignore_peer_ranges = ignore_peer_ranges or [
            "127.0.0.0/8",
            "224.0.0.0/24",
            "fe80::/10",
            "ff02::/16",
        ]
        ignore_peer_nets = [
            ipaddress.ip_network(str(pfx), strict=False) for pfx in ignore_peer_ranges
        ]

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

        # Validate BGP plugin
        job.event(f"validating NetBox BGP plugin for '{instance}'")
        if not self.has_plugin("netbox_bgp", instance, strict=True):
            msg = f"'{instance}' NetBox instance has no BGP plugin installed"
            job.event(msg, severity="ERROR")
            ret.errors.append(msg)
            ret.failed = True
            return ret

        # Validate VRF custom field
        job.event("validating BGP session VRF custom field")

        nb = self._get_pynetbox(instance, branch=branch, job=job)
        vrf_custom_field = _resolve_vrf_custom_field(
            vrf_custom_field, nb, job, self.name
        )

        log.info(
            f"{self.name} - Sync BGP peerings: processing {len(devices)} device(s) in '{instance}'"
        )
        job.event(
            f"syncing BGP peerings for {len(devices)} device(s) in '{instance}', dry_run={dry_run}"
        )

        # Fetch existing NetBox BGP sessions directly. get_bgp_peerings returns
        # name-keyed data and cannot represent multiple sessions with the same name.
        job.event(f"fetching BGP session data from NetBox for {len(devices)} device(s)")
        devices_result = self.get_devices(
            job=job, devices=devices, instance=instance, cache=False, branch=branch
        )
        if devices_result.errors:
            job.event("failed to fetch device data from NetBox", severity="ERROR")
            ret.errors.extend(devices_result.errors)
            ret.failed = True
            return ret

        # Report devices missing from NetBox while continuing with valid devices.
        valid_devices = set(devices_result.result)
        missing_devices = sorted(set(devices) - valid_devices)
        for device_name in missing_devices:
            msg = f"device '{device_name}' not found in NetBox"
            job.event(msg, severity="ERROR")
            log.error(msg)
            ret.errors.append(msg)

        devices = [
            device_name for device_name in devices if device_name in valid_devices
        ]
        if not devices:
            return ret

        nb_sessions = {device_name: [] for device_name in devices}
        device_names_by_id = {
            device_data["id"]: device_name
            for device_name, device_data in devices_result.result.items()
            if device_name in devices
        }
        if device_names_by_id:
            fetched_sessions = self.bulk_filter(
                nb.plugins.bgp.session,
                device_id=list(device_names_by_id),
            )
            for session in fetched_sessions:
                device_name = device_names_by_id.get(session.device.id)
                if device_name:
                    nb_sessions[device_name].append(session)

        # Fetch live BGP data from devices via Nornir parse_ttp
        job.event(
            f"fetching BGP session data from {len(devices)} device(s) via Nornir parse_ttp"
        )
        parse_data = self.client.run_job(
            "nornir",
            "parse_ttp",
            kwargs={"get": "bgp_neighbors", "FL": devices},
            workers="all",
            timeout=timeout,
        )

        # Build NetBox BGP sessions normalised dicts per device
        job.event("normalising NetBox BGP session data")
        for device_name in devices:
            # Normalise NetBox sessions for this device
            normalised_nb[device_name] = {}
            for nb_session in nb_sessions.get(device_name, []):
                sname = nb_session.name
                try:
                    normalised = normalise_nb_bgp_session(
                        dict(nb_session), vrf_custom_field=vrf_custom_field
                    )
                except Exception as e:
                    log.warning(
                        f"{self.name} - failed to normalise NetBox session '{sname}' for '{device_name}': {e}"
                    )
                    continue
                identity = bgp_session_identity(device_name, normalised)
                normalised_nb[device_name][identity] = normalised
        nb_session_count = sum(len(sessions) for sessions in normalised_nb.values())
        job.event(f"normalised {nb_session_count} NetBox BGP session(s)")

        ret.resources_unsupported = sorted(
            {
                device
                for wdata in parse_data.values()
                for device in wdata["resources_unsupported"]
            }
        )
        live_sessions = {}
        for wname, wdata in parse_data.items():
            ret.messages.extend(wdata["messages"])
            ret.resources_failed.extend(wdata["resources_failed"])
            reportable_failures = set(wdata["resources_failed"]).difference(
                ret.resources_unsupported
            )
            if wdata["failed"]:
                msg = (
                    f"{wname} - failed parse BGP peerings job for devices "
                    f"{', '.join(sorted(reportable_failures)) or 'unknown'}"
                )
                ret.errors.append(msg)
                log.warning(msg)
                job.event(msg, severity="WARNING")
                continue
            if reportable_failures:
                msg = (
                    f"{wname} failed to fetch BGP session data from devices "
                    f"{', '.join(sorted(reportable_failures))}"
                )
                job.event(msg, severity="ERROR")
                log.error(f"{self.name} - {msg}")
                ret.errors.append(msg)
            for device_name, host_sessions in wdata["result"].items():
                if device_name in ret.resources_unsupported:
                    continue
                sessions = live_sessions.setdefault(device_name, [])
                for session in host_sessions:
                    remote_range = session.get("remote_address_range")
                    if remote_range and session["remote_address"] != remote_range:
                        # Exclude learned neighbors from NetBox deletion candidates, too.
                        normalised_nb.get(device_name, {}).pop(
                            bgp_session_identity(device_name, session), None
                        )
                        continue
                    session = {**session, "device": device_name, "remote_prefix": None}
                    if remote_range:
                        session["remote_address"] = None
                        session["remote_prefix"] = str(
                            ipaddress.ip_network(remote_range, strict=False)
                        )
                    sessions.append(session)

        # Exit successfully when no selected device has a matching parser.
        if not ret.errors and set(devices).issubset(ret.resources_unsupported):
            ret.resources_failed = sorted(set(ret.resources_failed))
            return ret
        # A device without a live reply cannot contribute deletion candidates.
        for device_name in sorted(normalised_nb.keys() - live_sessions.keys()):
            normalised_nb.pop(device_name)
            if (
                device_name in ret.resources_unsupported
                or device_name in ret.resources_failed
            ):
                continue
            msg = f"{device_name} - no live BGP session data returned"
            ret.errors.append(msg)
            job.event(msg, severity="ERROR")
            ret.resources_failed.append(device_name)
        ret.resources_failed = sorted(set(ret.resources_failed))
        if not live_sessions:
            ret.failed = True
            return ret

        # Pre-seed lookups before rendering live session names.
        sessions_for_cache = [
            {"device": device_name, **session}
            for device_name, sessions in normalised_nb.items()
            for session in sessions.values()
        ]
        for sessions in live_sessions.values():
            sessions_for_cache.extend(sessions)
        if sessions_for_cache:
            job.event(
                f"pre-seeding BGP lookup cache from {len(sessions_for_cache)} NetBox/live session(s)"
            )
            preseed_bgp_lookup_cache(
                nb, sessions_for_cache, lookup_cache, job, self.bulk_filter, self.name
            )

        job.event("normalising live BGP session data")
        unresolved_ranges = set()
        for device_name, host_sessions in live_sessions.items():
            normalised_live.setdefault(device_name, {})
            for s in host_sessions:
                parsed_name = s.get("name")
                local_address = s.get("local_address")
                remote_address = s["remote_address"]
                remote_prefix = s["remote_prefix"]
                source_ip = None
                source_error = None
                if local_address:
                    try:
                        ipaddress.ip_address(local_address)
                    except ValueError:
                        source_error = (
                            f"{parsed_name or 'unknown'} - skipping, parsed local ip "
                            f"'{local_address}' is not a valid IP address"
                        )
                        local_address = None
                elif remote_prefix and s.get("local_interface"):
                    family = ipaddress.ip_network(remote_prefix).version
                    cache_key = (
                        "bgp_interface_ip",
                        device_name,
                        s["local_interface"],
                        family,
                    )
                    if cache_key not in lookup_cache:
                        device_id = devices_result.result[device_name]["id"]
                        addresses = nb.ipam.ip_addresses.filter(
                            device_id=device_id,
                            interface=s["local_interface"],
                            family=family,
                            fields="id,address,assigned_object",
                        )
                        # The device filter can also return virtual chassis members.
                        lookup_cache[cache_key] = next(
                            (
                                ip
                                for ip in addresses
                                if ip.assigned_object
                                and ip.assigned_object.device.id == device_id
                            ),
                            None,
                        )
                    source_ip = lookup_cache[cache_key]
                    if source_ip:
                        local_address = source_ip.address.split("/")[0]
                elif remote_address:
                    local_address = resolve_local_ip_via_peer(
                        device_name, remote_address, nb
                    )
                    if local_address:
                        msg = (
                            f"{parsed_name or remote_address} - resolved local ip "
                            f"'{local_address}' using peer ip"
                        )
                        log.info(msg)
                        job.event(msg)
                if not local_address:
                    if remote_prefix:
                        unresolved_ranges.add((device_name, remote_prefix))
                    if source_error:
                        log.warning(source_error)
                        job.event(source_error, severity="WARNING")
                    else:
                        msg = (
                            f"{parsed_name or remote_address or remote_prefix or 'unknown'} "
                            "- skipping, could not resolve local ip"
                        )
                        log.error(msg)
                        job.event(msg, severity="ERROR")
                    continue
                session_data = {
                    "device": device_name,
                    "name": parsed_name,
                    "description": s.get("description") or "",
                    "local_address": local_address,
                    "local_as": _normalise_bgp_identity_asn(s["local_as"]),
                    "remote_address": remote_address,
                    "remote_prefix": remote_prefix,
                    "remote_as": _normalise_bgp_identity_asn(s["remote_as"]),
                    "vrf": s.get("vrf"),
                    "status": ("active" if s.get("state") == "established" else status),
                    "peer_group": s.get("peer_group"),
                    "import_policies": s.get("import_policies"),
                    "export_policies": s.get("export_policies"),
                    "prefix_list_in": s.get("prefix_list_in"),
                    "prefix_list_out": s.get("prefix_list_out"),
                }
                try:
                    session_name = render_bgp_session_name(
                        name_template, session_data, lookup_cache
                    )
                except Exception as exc:
                    msg = (
                        f"failed to render name_template '{name_template}' for session "
                        f"'{parsed_name}' on '{device_name}': {exc}"
                    )
                    ret.errors.append(msg)
                    job.event(msg, severity="ERROR")
                    log.error(f"{self.name} - {msg}")
                    continue
                if not bgp_session_matches_filters(
                    session_data,
                    filter_by_remote_as=filter_by_remote_as,
                    filter_by_peer_group=filter_by_peer_group,
                    filter_by_description=filter_by_description,
                    ignore_peer_nets=ignore_peer_nets,
                ):
                    continue
                session_data["name"] = session_name
                if (session_data["vrf"] or "").lower() in ("default", "global"):
                    session_data["vrf"] = None
                identity = bgp_session_identity(device_name, session_data)
                if source_ip:
                    lookup_cache[("bgp_local_ip", identity)] = source_ip.id
                session_data.pop("device", None)
                normalised_live[device_name][identity] = session_data
        live_session_count = sum(len(sessions) for sessions in normalised_live.values())
        job.event(
            f"normalised {live_session_count} live BGP session(s) after applying filters"
        )

        for device_name in ret.resources_failed:
            normalised_nb.pop(device_name, None)

        for device_name, sessions in normalised_live.items():
            for identity, session in sessions.items():
                if identity in normalised_nb.get(device_name, {}):
                    session["description"] = apply_description_policy(
                        session["description"],
                        normalised_nb[device_name][identity]["description"],
                        preserve_description,
                    )

        # Single diff on the full normalised datasets
        job.event("calculating BGP session sync diff")
        identity_diff = self.make_diff(normalised_live, normalised_nb)
        if unresolved_ranges:
            # A configured range with an unresolved source is still present.
            for device_name, actions in identity_diff.items():
                actions["delete"] = [
                    identity
                    for identity in actions["delete"]
                    if (
                        device_name,
                        normalised_nb[device_name][identity]["remote_prefix"],
                    )
                    not in unresolved_ranges
                ]
        full_diff = bgp_session_name_from_identity_diff(
            identity_diff, normalised_live, normalised_nb
        )
        create_count = sum(len(actions["create"]) for actions in identity_diff.values())
        update_count = sum(len(actions["update"]) for actions in identity_diff.values())
        delete_count = sum(len(actions["delete"]) for actions in identity_diff.values())
        in_sync_count = sum(
            len(actions["in_sync"]) for actions in identity_diff.values()
        )
        job.event(
            "BGP session sync diff complete: "
            f"{create_count} create, {update_count} update, "
            f"{delete_count} delete, {in_sync_count} in sync"
        )

        ret.diff = full_diff
        ret.result = {
            device_name: SyncActionSummary(in_sync=actions["in_sync"]).model_dump()
            for device_name, actions in full_diff.items()
        }
        device_results = ret.result
        # Return dry-run results per device.
        if dry_run is True:
            job.event(
                "dry-run requested, returning BGP session sync diff without changes"
            )
            ret.result = full_diff
            ret.dry_run = True
            return ret
        if not sync_diff_has_changes(full_diff):
            job.event("no BGP peerings sync changes required")
            return ret
        if with_approval and not review_sync_task_result(
            job, "BGP peerings sync", full_diff
        ):
            ret.status = "skipped"
            ret.result = full_diff
            ret.dry_run = True
            ret.messages.append("review declined; changes were not applied")
            return ret

        # Build create requests from the normalized live sessions.
        job.event("preparing BGP session create payloads")
        bulk_create = [
            {**normalised_live[device_name][identity], "device": device_name}
            for device_name, actions in identity_diff.items()
            for identity in actions["create"]
        ]
        job.event(f"prepared {len(bulk_create)} BGP session create payload(s)")

        # Build bulk_update list from full_diff
        job.event("preparing BGP session update payloads")
        bulk_update = []
        for device_name, actions in identity_diff.items():
            for identity, field_changes in actions["update"].items():
                entry = {"id": normalised_nb[device_name][identity]["id"]}
                for field, change in field_changes.items():
                    new_value = change["new_value"]
                    if field == "name":
                        entry["new_name"] = new_value
                    elif field in ("import_policies", "export_policies"):
                        entry[field] = new_value if new_value is not None else []
                    elif field in ("prefix_list_in", "prefix_list_out"):
                        entry[field] = new_value if new_value else None
                    else:
                        entry[field] = new_value
                bulk_update.append(entry)
        job.event(f"prepared {len(bulk_update)} BGP session update payload(s)")

        # Delegate writes to create_bgp_peering and update_bgp_peering
        if bulk_create:
            job.event(f"creating {len(bulk_create)} BGP session(s) from sync diff")
            create_result = self.create_bgp_peering(
                job=job,
                instance=instance,
                bulk_create=bulk_create,
                rir=rir,
                message=message,
                branch=branch,
                create_reverse=False,
                vrf_custom_field=vrf_custom_field,
                lookup_cache=lookup_cache,
                batch_size=batch_size,
            )
            ret.errors.extend(create_result.errors)
            created_names = create_result.result.get("created", [])
            for device_name, actions in full_diff.items():
                for sname in actions["create"]:
                    if sname in created_names:
                        device_results[device_name]["created"].append(sname)
            if create_result.failed:
                ret.failed = True
                return ret
        else:
            job.event("no BGP sessions to create")

        if bulk_update:
            job.event(f"updating {len(bulk_update)} BGP session(s) from sync diff")
            update_result = self.update_bgp_peering(
                job=job,
                instance=instance,
                bulk_update=bulk_update,
                rir=rir,
                message=message,
                branch=branch,
                vrf_custom_field=vrf_custom_field,
                lookup_cache=lookup_cache,
                batch_size=batch_size,
            )
            ret.errors.extend(update_result.errors)
            updated_ids = set(update_result.result.get("updated", []))
            for device_name, actions in identity_diff.items():
                for identity in actions["update"]:
                    old_session = normalised_nb[device_name][identity]
                    old_name = old_session["name"]
                    if old_session["id"] in updated_ids:
                        device_results[device_name]["updated"].append(
                            old_name or normalised_live[device_name][identity]["name"]
                        )
            if update_result.failed:
                ret.failed = True
                return ret
        else:
            job.event("no BGP sessions to update")

        # Batch-fetch deletion candidates by ID since names can repeat.
        if process_deletions:
            job.event("processing BGP session deletions")
            nb = self._get_pynetbox(instance, branch=branch, job=job)
            if message:
                nb.http_session.headers["X-Changelog-Message"] = message
            all_deletions: Dict[int, str] = {}
            for device_name, actions in identity_diff.items():
                for identity in actions["delete"]:
                    session_data = normalised_nb[device_name][identity]
                    if session_data["name"]:
                        all_deletions[session_data["id"]] = device_name
            if all_deletions:
                job.event(f"fetching {len(all_deletions)} BGP session(s) to delete")
                sessions_to_delete = self.bulk_filter(
                    nb.plugins.bgp.session,
                    id=list(all_deletions),
                    fields="id,name",
                )
                for session in sessions_to_delete:
                    device_name = all_deletions[session.id]
                    try:
                        session.delete()
                        device_results[device_name]["deleted"].append(session.name)
                        msg = (
                            f"deleted BGP session '{session.name}' for '{device_name}'"
                        )
                        job.event(msg)
                        log.info(f"{self.name} - {msg}")
                    except Exception as e:
                        msg = f"failed to delete BGP session '{session.name}' for '{device_name}': {e}"
                        ret.errors.append(msg)
                        log.error(f"{self.name} - {msg}")
            else:
                job.event("no BGP sessions to delete")
        elif delete_count:
            job.event(
                f"skipping {delete_count} BGP session deletion(s), process_deletions=False"
            )
        else:
            job.event("no BGP sessions to delete")

        job.event("BGP peerings sync complete")

        return ret
