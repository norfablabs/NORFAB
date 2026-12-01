---
tags:
  - netbox
---

# Netbox Sync Device IP Task

> task api name: `sync_device_ip`

The Netbox Sync Device IP Task synchronizes IP address assignments from live network devices into NetBox using a normalized desired/current state model and bulk-reconciliation. The task computes an explicit action plan — create, update, or mark in-sync — and applies it in a single pair of bulk API calls.

## How It Works

The task follows a three-step pipeline:

1. **Collect live state** — Run a Nornir [`parse_ttp`](../nornir/services_nornir_service_tasks_parse.md) job against the target devices to collect live IPv4 and IPv6 addresses per interface.
2. **Fetch NetBox state** — Retrieve all existing IP address objects from NetBox that match any discovered address value.
3. **Reconcile** — Compare live addresses against NetBox records and classify each IP as:
    - **create** — no reusable candidate remains after interface and VRF selection
    - **update** — a reusable record is unassigned or needs a managed role or VRF change
    - **in_sync** — the address is on the target interface and no managed change is needed

NetBox candidates are searched by host address without using the prefix length.
When several records have the same address, interface assignment takes priority
over VRF and unassigned-record fallback matching.

Roles are synchronized from the normalized TTP interface data. The
`ip_address_role` value is written to NetBox when present, including roles such
as `secondary`, `anycast`, and `vip`. The task also applies these fallbacks:

- Interfaces whose name starts with `loopback` or `lo` → role `loopback`
- Addresses that fall within any configured `anycast_ranges` prefix → role `anycast`
- All other addresses → no role (standard unicast)

Configured `anycast_ranges` take precedence over the parsed role. A parsed role
takes precedence over loopback-name inference.

Parsed live `anycast` addresses extend the task's anycast ranges with IPv4
`/32` or IPv6 `/128` host networks before reconciliation. These discovered
ranges apply across VRFs for this task invocation and correct overlapping
Netbox records to the `anycast` role without requiring configured ranges.

Addresses with a parsed `vrrp`, `glbp`, `hsrp`, or `carp` role are excluded
from this task. The
[`sync_vrrp`](services_netbox_service_tasks_sync_vrrp.md) task exclusively
creates or reuses VRRP addresses and assigns them to the appropriate NetBox
FHRP group. Matching IP records assigned to any non-interface NetBox object are
also excluded so this task cannot reassign or duplicate records owned by
another synchronization domain. Truly unassigned records remain eligible for
reuse.

![Netbox Sync Device Interfaces](../../images/Netbox_Service_Sync_Interfaces.jpg)

1. Client submits an on-demand request to the NorFab Netbox worker to sync device IP addresses
2. Netbox worker sends a job request to the Nornir service to fetch live interface data from devices
3. Nornir service collects IP address data from the network using `parse_ttp`
4. Nornir returns normalized interface and IP data to the Netbox worker
5. Netbox worker reconciles live addresses against NetBox and applies bulk create/update operations

## Output

Devices without an interface parser are listed in `resources_unsupported`.

If a mapped interface is missing from Netbox, the task returns one warning in
`messages` for each eligible IP it skips. Run `sync_device_interfaces` with
the same interface map to create the interface, then rerun IP sync.

Both dry-run and live-run modes return the same per-device structure keyed by device name:

```json
{
    "<device>": {
        "created": ["10.0.0.1/31", "192.168.1.1/32"],
        "updated": ["10.0.0.3/31"],
        "in_sync": ["10.0.0.5/31", "2001:db8::1/128"]
    }
}
```

The top-level `diff` field always contains the per-device reconciliation plan,
including when every address is already synchronized:

```json
{
    "<device>": {
        "create": [],
        "update": {},
        "delete": [],
        "in_sync": ["10.0.0.5/31", "2001:db8::1/128"]
    }
}
```

The task does not delete IP addresses, so `delete` is always empty.

**Dry-run mode** (`dry_run=True`) returns what *would* be created or updated without making any changes to NetBox.

**With Approval** — Pass `with_approval=True` to use interactive NFCLI workflow. Sync task displays its preview, and waits for approval before applying changes. Declining at that point will return dry-run result.

!!! note
    
    When both `dry-run` and `with_approval` are `True`, `dry-run` logic ignored.

**Live-run mode** (`dry_run=False`, default) applies changes and returns the same structure showing what was done.

## Filtering

IP addresses and interfaces can be scoped before reconciliation. All filters are applied at the live-data collection phase, so excluded addresses are completely ignored — they are neither created nor updated.

- `filter_by_name` — glob pattern matched against interface names, e.g. `"Loopback*"` or `"Ethernet[1-4]"`. Interfaces not matching are skipped entirely.
- `filter_by_description` — glob pattern matched against interface descriptions, e.g. `"uplink*"`. Interfaces not matching are skipped.
- `filter_by_prefix` — CIDR prefix such as `"10.0.0.0/8"`. Only IP addresses whose host address falls within the prefix are included; supports both IPv4 and IPv6.
- `filter_by_ip` — glob pattern matched against the host portion of the IP address (without prefix length), e.g. `"10.0.1.*"`. Only matching addresses are included.

Multiple filters combine as intersection — all specified conditions must be satisfied for an IP to be included.

## Interface Mapping

Use `interface_map` to translate live interface names to their NetBox names.
Rules are evaluated in order and the first matching device name, device type,
and literal interface-name substring wins. Mapping occurs before
`filter_by_name`, role inference, and NetBox interface lookup. Use the same map
for `sync_device_interfaces` and `sync_device_ip` so IP addresses are assigned
to the interfaces created by interface sync.

Rules can be supplied inline or through an `nf://` YAML file:

```yaml
- device_name: "fn-ceos-sp-*"
  device_type: "Arista *"
  match: "Loopback"
  replace: "NetBoxLoopback"
```

## Existing IP Selection

For each live address, the task uses this order:

1. Reuse the matching IP already assigned to the target interface.
2. If no interface match exists, apply the `ignore_vrf` rule.
3. Reuse the first matching unassigned IP, if available.
4. Otherwise, create the IP or report a conflict according to its role.

| Scenario | `ignore_vrf=True` (default) | `ignore_vrf=False` |
|---|---|---|
| Same IP is assigned to the target interface | Reuse it and leave its VRF unchanged. For example, an IP discovered in `BLUE` but stored in `RED` remains in `RED`. | Reuse it and update its VRF to the VRF of the IP discovered from the live device. The existing record ID and assignment are preserved. |
| Same IP is unassigned in NetBox | Reuse the first unassigned record across all VRFs, assign it to the interface, and leave its VRF unchanged. | Reuse the first unassigned record in the VRF of the IP discovered from the live device and assign it to the interface. |
| Only an unassigned IP in another VRF exists | Reuse it and preserve its current VRF. | Ignore it and create a record in the VRF of the IP discovered from the live device. |
| Same non-shared IP is assigned to another interface | Report a duplicate conflict. | Report a conflict when it is in the same VRF as the IP discovered from the live device. A record in another VRF does not match, so a new record is created in the discovered IP's VRF. |
| Same IP is assigned to a non-interface object | Exclude the live address from IP synchronization. | Exclude the live address when the existing record is in the discovered IP's VRF. |
| Same anycast or VIP IP is assigned to another interface | Create another record with the shared role for the target interface without a VRF. | Create another record with the shared role for the target interface in the VRF of the IP discovered from the live device. |
| No matching IP exists | Create and assign an IP without a VRF. | Create and assign an IP in the VRF of the IP discovered from the live device. |

### Anycast and VIP Support

Addresses within `anycast_ranges` receive the `anycast` role. An existing
anycast record on the target interface is reused, so repeated syncs do not add
another copy to that interface. If the same anycast address belongs to another
interface, NetBox receives a separate record for the target interface.
The same assignment behavior applies to addresses with the `vip` role parsed
from live data or found on an existing NetBox IP. An unassigned VIP record can
be reused once; subsequent interfaces receive separate records. Repeated syncs
reuse the record already assigned to each target interface.

!!! note

    If the same IP already has the `anycast` role in NetBox and is assigned to
    another interface, the IP discovered from the live device automatically
    receives the `anycast` role. This applies even when `anycast_ranges` is not
    provided.

Set `anycast_ranges` to a prefix string, list of prefixes, or an `nf://` URL to a YAML file containing a list of prefixes:

```python
anycast_ranges = "10.0.250.0/24"
anycast_ranges = ["10.0.250.0/24", "2001:db8:ffff::/48"]
anycast_ranges = "nf://netbox/anycast_ranges.yaml"
```

```yaml
- 10.0.250.0/24
- 2001:db8:ffff::/48
```

### Duplicate IP Guard

Before executing bulk writes the task checks that no IP address without the `anycast` or `vip` role appears more than once across the combined create and update payloads. If a duplicate is detected, all copies are removed from the payload and an error is recorded in the result, preventing NetBox from receiving conflicting assignments in a single request.

## Deletion Behavior

By default, all discovered live IP addresses are managed by this task. Addresses present in NetBox but absent from live devices are left untouched. There is no explicit deletion mechanism — instead, unused addresses are managed through standard NetBox administrative procedures.

## Branching Support

The task is branch-aware and can push changes into a NetBox branch. The [Netbox Branching Plugin](https://github.com/netboxlabs/netbox-branching) must be installed. Specify the `branch` parameter; the branch is created automatically if it does not already exist.

## Bulk Request Batching

List-based NetBox writes are sent as sequential requests containing at most
`batch_size` objects. The default is 1000; set any integer greater than zero to
tune the request size. Each batch emits matching progress event and log messages. If
a request fails, the task stops and returns the results recorded for earlier
successful batches.

## Examples

=== "CLI"

    Sync IP addresses for a list of devices:

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 ceos-spine-2
    ```

    Preview changes without writing to NetBox (dry run):

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 dry-run
    ```

    Sync only loopback interface addresses:

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 filter-by-name "Loopback*"
    ```

    Map live interface names before filtering and assignment:

    ```
    nf#netbox sync ip-addresses devices fn-ceos-sp-1 interface-map nf://netbox/interface_map.yaml filter-by-name "NetBoxLoopback*"
    ```

    Sync only addresses within a specific prefix:

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 filter-by-prefix "10.3.0.0/16"
    ```

    Classify addresses in an anycast range and sync all devices:

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 ceos-spine-2 ceos-leaf-1 anycast-ranges 10.0.250.0/24
    ```

    Sync IPs with discovered interface VRFs:

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 ignore-vrf false
    ```

    Sync into a NetBox branch:

    ```
    nf#netbox sync ip-addresses devices ceos-spine-1 ceos-spine-2 branch sprint-42-ips
    ```

    Sync using Nornir host filters instead of explicit device names:

    ```
    nf#netbox sync ip-addresses FC spine
    ```

=== "Python"

    ```python
    from norfab.core.nfapi import NorFab

    nf = NorFab(inventory="./inventory.yaml")
    nf.start()
    client = nf.make_client()

    # sync IP addresses for specific devices
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2"],
        },
    )

    # dry run — preview creates/updates without writing to NetBox
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2"],
            "dry_run": True,
        },
    )

    # restrict sync to loopback interfaces only
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1"],
            "filter_by_name": "Loopback*",
        },
    )

    # restrict sync to addresses within a specific prefix
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2"],
            "filter_by_prefix": "10.3.0.0/16",
        },
    )

    # restrict sync to addresses matching a glob pattern
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1"],
            "filter_by_ip": "10.3.4.*",
        },
    )

    # restrict sync to interfaces with a specific description pattern
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1"],
            "filter_by_description": "uplink*",
        },
    )

    # classify addresses in anycast ranges and sync all fabric devices
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2", "ceos-leaf-1", "ceos-leaf-2"],
            "anycast_ranges": "10.0.250.0/24",
        },
    )

    # multiple anycast ranges (IPv4 and IPv6)
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2"],
            "anycast_ranges": ["10.0.250.0/24", "2001:db8:ffff::/48"],
        },
    )

    # associate IPs with discovered interface VRFs
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1"],
            "ignore_vrf": False,
        },
    )

    # map live interface names to their NetBox names
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["fn-ceos-sp-1"],
            "interface_map": "nf://netbox/interface_map.yaml",
            "filter_by_name": "NetBoxLoopback*",
        },
    )

    # sync into a NetBox branch
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2"],
            "branch": "sprint-42-ips",
        },
    )

    # use Nornir host filters instead of explicit device names
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "FC": "spine",
        },
    )

    # combine filters: loopback interfaces within a specific prefix, dry run
    result = client.run_job(
        "netbox",
        "sync_device_ip",
        workers="any",
        kwargs={
            "devices": ["ceos-spine-1", "ceos-spine-2"],
            "filter_by_name": "Loopback*",
            "filter_by_prefix": "10.3.4.0/24",
            "dry_run": True,
        },
    )

    nf.destroy()
    ```

## NORFAB Netbox Sync Device IP Command Shell Reference

NorFab shell supports these command options for the `sync_device_ip` task:

```bash
nf# man tree netbox.sync.ip-addresses
root
└── netbox:    Netbox service
    └── sync:    Sync Netbox data
        └── ip-addresses:    Sync device IP addresses with NetBox
            ├── timeout:    Job timeout in seconds
            ├── workers:    Filter worker to target, default 'any'
            ├── verbose-result:    Control output details, default 'False'
            ├── progress:    Display progress events, default 'True'
            ├── instance:    Netbox instance name to target
            ├── dry-run:    Return reconciliation plan without pushing changes to NetBox
            ├── devices:    List of NetBox device names to sync
            ├── anycast-ranges:    IP prefix(es) used to classify addresses as anycast role
            ├── ignore-vrf:    Ignore discovered interface VRFs during IP sync
            ├── interface-map:    Ordered rules mapping live interface names to preferred NetBox names
            ├── filter-by-name:    Glob pattern to restrict sync by interface name, e.g. 'Loopback*'
            ├── filter-by-description:    Glob pattern to restrict sync by interface description
            ├── filter-by-prefix:    CIDR prefix to restrict sync to addresses within it, e.g. '10.0.0.0/8'
            ├── filter-by-ip:    Glob pattern to restrict sync by IP host address, e.g. '10.0.1.*'
            ├── branch:    Branching plugin branch name to push changes into
            ├── FO:    Filter Nornir hosts using Filter Object
            ├── FB:    Filter Nornir hosts by name using Glob Patterns
            ├── FH:    Filter Nornir hosts by hostname
            ├── FC:    Filter Nornir hosts by name containment
            ├── FR:    Filter Nornir hosts by name using Regular Expressions
            ├── FG:    Filter Nornir hosts by group
            ├── FP:    Filter Nornir hosts by hostname using IP Prefix
            ├── FL:    Filter Nornir hosts by names list
            ├── FM:    Filter Nornir hosts by platform
            └── FN:    Negate the Nornir host filter match
nf#
```

## Python API Reference

::: norfab.workers.netbox_worker.netbox_worker.NetboxWorker.sync_device_ip
