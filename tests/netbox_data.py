import argparse
import logging
import re
import traceback
from collections import defaultdict
from pathlib import Path

import pynetbox
import requests
import yaml

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(pathname)s:%(lineno)d %(levelname)s - %(message)s",
)
log = logging.getLogger(__name__)

NB_VERSION = None
NB_URL = "http://netbox.lab:8000/"
NB_URL_SSL = "https://netbox.lab:443/"
NB_USERNAME = "admin"
NB_PASSWORD = "admin"
# NB_API_TOKEN = "0123456789abcdef0123456789abcdef01234567"
NB_API_TOKEN = "nbt_YE8yDqZepeM6.VNbftetSfVBjap23WoRWlMWJOQz40kKmGkQJih9e"
NB_SECRETS_PRIVATE_KEY = """
-----BEGIN RSA PRIVATE KEY-----
MIIEowIBAAKCAQEAqlYAwxqIYx1rE3ZHfbSVKpVQXdvjkDYvFAIzApenoGZMr95u
nam1x/Zx6zPISdZt67Wy+g3W4by2TcpKArncAMA/mKUAgBDhob2pa2XUdKs/Mkhk
Dz7A9dbSmx9kMwkw/dmVq5F988ffVZWB+o8nRXkB/sbbIykeg6SFG+P9/OJfO1bb
JsBxpLAkRu1w7Gxmc62UdhQjniFwTQEEeCJhHnMsLfiBXHwJKVVbmWdTTV/fIVdi
cUYgm8fBzt17uaTqi6cNt/MFZd9EjIeKI6K06k5hNRSiIWUqhp8+LP0vwvV/TCc6
AFpbr/6jfwooNyJWyva6Q4Bni6s5xcyS6a7PQQIDAQABAoIBACGu9aIfTFKrRdoY
pO0FCY1c7wJMghzpthgTEkLEOhv0Ntx9VCr93Spgf+kGuafuTRjUOsMLew9zKarK
4qVU2x5T5g+Zq3ZnwDKjho3sGl4C4jGfkpfYLUDAHTAbPk2AVw2P2jLOB9XuE6pB
MS2a4uVwVzZqXPnAPx5BqafZB0gbKfoEjYabJRlplqLd19qYalcmmnd/qfWq8AQr
FL6acCeXiz5Su/Si0pVYG91V31rERG8K+BTYD60BpMd7uXuHlZhEmZZnELmHdYrE
AMS65kmL3w6PBHvk45CLZqJlq6Syj7zY69qqPxT31/rDWY8BDjY2GgFTCFiePM7V
e1fH77UCgYEAwx/gp4wVRRE6QUt6JiC4+pjpw0/bM1fsVVOK1Xa3kbWzpLCeq9zd
0Z3Vv4VquSawlKRlktRU2UPPJpB0bqq82zocY8LFKRwDALZEVQge8kiiBDig4ylB
ZoD0oaFIBMy5GlloPwwN1nPDCg4QrBC6lZz3FP886etWbeGroGdDYKUCgYEA33pS
fcuJDQdSHLZuoYUDQFOUBq3fMIQOvZFu21dNO/GqV4uxP1hXt6rkj4LS3UA6fqBL
mlTu8ACZpBN2GAqD1AqRi7/rt+unCbFw8OTnJQKC8/aZRE/Xub3klZs7mquab9qb
7Hz00zKu+HVUIJStQL9LQzO4KAHA8XX3v3nitW0CgYAbFOmRV5f8Jg/30An8EL6b
yW1odkTuM13R2e6DAh8oUhfE296p69W9qjJoipPtbrlDaC3Q2zeLkCXILHR8h6X+
p2oZToce1Yx1JNcHFkF1Ty9tdo6d+LPjDjLl3ASq5d8rEQ2u8nVZNmfzlVArEYdU
DJ0ehO5naQpt5cx0TuDDIQKBgQCB6Kilabj8suG/wSkkiZ7vOOaWz2Ir4Mh02GL5
7JEAJKaiB5l8uk0bfqMo7aLIbPrT+ziXuYHAUIj/wTRoG0yw6YfcFi/flYRfdR+z
WU0ozYH0cch81nEQD1wev8NxUQoQtaLoYWcskoz177Z8zhC8z7bflOQblZFki+/+
BcuNLQKBgHp3+eFXuzAvGCpA1hczjUPTlVHOpP6AXW6nmiAjC1gD/T08GT7te++N
6OnAaBM9ufB6j5h+Dj/d3IfSi183yq5UoZG5RaajluEqEiz9YVOPFgGW9rZlatIp
vbHXhXuOco78DrAGLALXh8+TLESqu4XXsJJrIHcBA8tbYN9dDuHo
-----END RSA PRIVATE KEY-----
"""

# which Netbox secrets plugin to use
NB_SECRETS_PLUGIN = "netbox_secrets"

# Import this into Netbox manually
patch_panel_import_data = """
---
manufacturer: Generic
model: 24-port LC Patch Panel
slug: 24-port-lc-patch-panel
u_height: 1
front-ports:
  - name: FrontPort1
    type: lc
    rear_port: RearPortTrunk1
    rear_port_position: 1
  - name: FrontPort2
    type: lc
    rear_port: RearPortTrunk1
    rear_port_position: 2
  - name: FrontPort3
    type: lc
    rear_port: RearPortTrunk1
    rear_port_position: 3
  - name: FrontPort4
    type: lc
    rear_port: RearPortTrunk1
    rear_port_position: 4
  - name: FrontPort5
    type: lc
    rear_port: RearPort5
  - name: FrontPort6
    type: lc
    rear_port: RearPort6
  - name: FrontPort7
    type: lc
    rear_port: RearPort7
  - name: FrontPort8
    type: lc
    rear_port: RearPort8
rear-ports:
  - name: RearPortTrunk1
    type: mpo
    positions: 4
  - name: RearPort5
    type: lc
    positions: 1
  - name: RearPort6
    type: lc
    positions: 1
  - name: RearPort7
    type: lc
    positions: 1
  - name: RearPort8
    type: lc
    positions: 1
"""


def slugify(name):
    return re.sub(r"\W+", "-", name.lower())


# list of netbox deice inventory keys to verify device data retrieved from Netbox
netbox_device_data_keys = [
    "airflow",
    "asset_tag",
    "config_context",
    "custom_field_data",
    "device_type",
    "last_updated",
    "location",
    "name",
    "platform",
    "position",
    "primary_ip4",
    "primary_ip6",
    "rack",
    "serial",
    "site",
    "status",
    "tags",
    "tenant",
]

netbox_tasks_device_data_keys = [
    "airflow",
    "asset_tag",
    "cluster",
    "comments",
    "config_context",
    "created",
    "custom_fields",
    "device_type",
    "display",
    "face",
    "id",
    "last_updated",
    "local_context_data",
    "location",
    "name",
    "parent_device",
    "platform",
    "position",
    "primary_ip",
    "primary_ip4",
    "primary_ip6",
    "rack",
    "serial",
    "site",
    "status",
    "tags",
    "tenant",
    "url",
    "vc_position",
    "vc_priority",
    "virtual_chassis",
]

regions = [
    {"name": "APAC"},
    {"name": "EMEA"},
]

tenants = [{"name": "SALTNORNIR"}, {"name": "NORFAB"}]

sites = [
    {
        "name": "SALTNORNIR-LAB",
        "tenant": {"name": "SALTNORNIR"},
        "region": {"name": "APAC"},
    },
    {
        "name": "SALTNORNIR-LAB2",
        "tenant": {"name": "SALTNORNIR"},
        "region": {"name": "APAC"},
    },
    {
        "name": "NORFAB-LAB",
        "tenant": {"name": "NORFAB"},
        "region": {"name": "APAC"},
    },
]

racks = [
    {
        "name": "R101",
        "site": {"name": "SALTNORNIR-LAB"},
        "tenant": {"name": "SALTNORNIR"},
    },
    {
        "name": "R201",
        "site": {"name": "SALTNORNIR-LAB"},
        "tenant": {"name": "SALTNORNIR"},
    },
    {
        "name": "R301",
        "site": {"name": "SALTNORNIR-LAB"},
        "tenant": {"name": "SALTNORNIR"},
    },
    {
        "name": "R401",
        "site": {"name": "SALTNORNIR-LAB2"},
        "tenant": {"name": "SALTNORNIR"},
    },
    {
        "name": "R123",
        "site": {"name": "NORFAB-LAB"},
        "tenant": {"name": "NORFAB"},
    },
]

manufacturers = [
    {"name": "SaltNornir"},
    {"name": "SaltStack"},
    {"name": "Arista"},
    {"name": "Cisco"},
    {"name": "Generic"},
    {"name": "Juniper"},
]

tags = [
    {"name": "nrp3"},
    {"name": "ACCESS"},
    {"name": "nornir-worker-1"},
    {"name": "nornir-worker-2"},
    {"name": "nornir-worker-4"},
    {"name": "NORFAB"},
]

device_types = [
    {
        "model": "Salt-Nornir-Proxy-Minion",
        "manufacturer": {"name": "SaltStack"},
    },
    {
        "model": "KeyMaster",
        "manufacturer": {"name": "SaltNornir"},
    },
    {
        "model": "Arista cEOS",
        "manufacturer": {"name": "Arista"},
    },
    {
        "model": "XVR9000",
        "manufacturer": {"name": "Cisco"},
    },
    {
        "model": "vMX",
        "manufacturer": {"name": "Juniper"},
    },
    {
        "model": "24-port LC Patch Panel",
        "manufacturer": {"name": "Generic"},
        "front-ports": [
            {
                "name": "FrontPort1",
                "type": "lc",
                # "rear_port": "RearPortTrunk1",
                # "rear_port_position": 1,
                "rear_ports": [
                    {
                        "position": 1,
                        "rear_port": "RearPortTrunk1",
                        "rear_port_position": 1,
                    }
                ],
            },
            {
                "name": "FrontPort2",
                "type": "lc",
                # "rear_port": "RearPortTrunk1",
                # "rear_port_position": 2,
                "rear_ports": [
                    {
                        "position": 2,
                        "rear_port": "RearPortTrunk1",
                        "rear_port_position": 2,
                    }
                ],
            },
            {
                "name": "FrontPort3",
                "type": "lc",
                # "rear_port": "RearPortTrunk1",
                # "rear_port_position": 3,
                "rear_ports": [
                    {
                        "position": 3,
                        "rear_port": "RearPortTrunk1",
                        "rear_port_position": 3,
                    }
                ],
            },
            {
                "name": "FrontPort4",
                "type": "lc",
                # "rear_port": "RearPortTrunk1",
                # "rear_port_position": 4,
                "rear_ports": [
                    {
                        "position": 4,
                        "rear_port": "RearPortTrunk1",
                        "rear_port_position": 4,
                    }
                ],
            },
            {
                "name": "FrontPort5",
                "type": "lc",
                # "rear_port": "RearPort5"
                "rear_ports": [
                    {"position": 1, "rear_port": "RearPort5", "rear_port_position": 1}
                ],
            },
            {
                "name": "FrontPort6",
                "type": "lc",
                # "rear_port": "RearPort6"
                "rear_ports": [
                    {"position": 1, "rear_port": "RearPort6", "rear_port_position": 1}
                ],
            },
            {
                "name": "FrontPort7",
                "type": "lc",
                # "rear_port": "RearPort7"
                "rear_ports": [
                    {"position": 1, "rear_port": "RearPort7", "rear_port_position": 1}
                ],
            },
            {
                "name": "FrontPort8",
                "type": "lc",
                # "rear_port": "RearPort8"
                "rear_ports": [
                    {"position": 1, "rear_port": "RearPort8", "rear_port_position": 1}
                ],
            },
        ],
        "rear-ports": [
            {"name": "RearPortTrunk1", "type": "mpo", "positions": 4},
            {"name": "RearPort5", "type": "lc", "positions": 1},
            {"name": "RearPort6", "type": "lc", "positions": 1},
            {"name": "RearPort7", "type": "lc", "positions": 1},
            {"name": "RearPort8", "type": "lc", "positions": 1},
        ],
    },
]

device_roles = [
    {"name": "VirtualRouter", "color": "00ff00"},  # green
    {"name": "KeyMaster", "color": "ff0000"},  # red
    {"name": "ProxyMinion", "color": "0000ff"},  # blue
    {"name": "PatchPanel", "color": "0000fa"},
]

platforms = [
    {
        "name": "arista_eos",
        "manufacturer": {"name": "Arista"},
    },
    {
        "name": "cisco_xr",
    },
    {
        "name": "juniper_junos",
        "manufacturer": {"name": "Juniper"},
    },
]

prefixes = [
    {
        "prefix": "198.19.64.0/20",
        "description": "NORFAB ACME DESIGN ALLOCATION POOL",
    },
    {"prefix": "198.19.236.0/24", "description": "NORFAB NORNIR TEMPLATE IP POOL"},
    {"prefix": "10.0.0.0/24", "description": "TEST NEXT IP PREFIX"},
    # Separate persistent VRF1 pools for metadata and branching IP tests.
    {
        "prefix": "198.19.250.16/30",
        "description": "NORFAB CREATE IP VRF METADATA",
        "vrf": {"name": "VRF1"},
    },
    {
        "prefix": "198.19.250.20/30",
        "description": "NORFAB CREATE IP VRF BRANCH",
        "vrf": {"name": "VRF1"},
    },
    {"prefix": "10.1.0.0/24", "description": "TEST CREATE PREFIXES"},
    {
        "prefix": "10.2.0.0/24",
        "description": "TEST CREATE PREFIXES WITH VRF",
        "vrf": {"name": "VRF1"},
    },
    {"prefix": "10.0.2.0/24", "description": "TEST_BGP_PEERINGS"},
    {"prefix": "10.0.1.0/30", "description": "Point to point link"},
    {"prefix": "198.18.250.0/24", "description": "TEST_SYNC_VRRP"},
    {"prefix": "198.18.251.0/24", "description": "TEST_SYNC_VRRP"},
    {"prefix": "198.18.252.0/24", "description": "TEST_SYNC_VRRP"},
    {"prefix": "198.19.238.0/24", "description": "TEST_SYNC_VRRP"},
    {"prefix": "10.123.123.0/24", "description": "TEST_SYNC_VRRP"},
    {"prefix": "2123:1111:1111:1111::/64", "description": "TEST_SYNC_VRRP"},
    {"prefix": "1.0.1.0/24", "description": "Loopback addresses"},
    {"prefix": "1.0.100.0/24", "description": "Loopback addresses"},
    {"prefix": "1.0.10.0/24", "description": "Subinterface addresses"},
    {
        "prefix": "192.168.100.0/24",
        "description": "Test IP allocation by role and site",
        "role": {"slug": "prefix_role_1"},
        "scope_type": "dcim.site",
        "scope_name": "NORFAB-LAB",
    },
    {
        "prefix": "172.16.1.100/30",
        "description": "For bgp sync test_sync_bgp_peerings_resolve_local_ip_via_peer test",
    },
    {
        "prefix": "172.81.1.100/30",
        "description": "Isolated BGP peer local IP resolution test",
    },
]

prefix_roles = [
    {"name": "PREFIX_ROLE_1", "slug": slugify("PREFIX_ROLE_1")},
    {"name": "PREFIX_ROLE_2", "slug": slugify("PREFIX_ROLE_2")},
]

ip_addresses = [
    # Persistent, read-only IP references owned by design custom-field tests.
    {
        "address": "198.19.243.10/32",
        "description": "NORFAB design custom-field reference A",
    },
    {
        "address": "198.19.243.11/32",
        "description": "NORFAB design custom-field reference B",
    },
    {"address": "1.0.1.4/32"},
    {"address": "1.0.1.5/32"},
    {"address": "1.0.100.1/32"},
    {"address": "10.0.0.1/30"},
    {"address": "10.0.0.2/30"},
    {"address": "10.0.1.1/30"},
    {"address": "10.0.1.2/30"},
    # BGP peering IPs
    {"address": "10.0.2.1/30"},  # eth105 fceos4
    {"address": "10.0.2.2/30"},  # eth105 fceos5
    {"address": "10.0.2.4/31"},  # eth106 fceos4
    {"address": "10.0.2.5/31"},  # eth106 fceos5
    {"address": "10.0.2.10/30"},  # eth107 fceos5
    {"address": "10.0.2.8/30"},  # fceos4-fceos5-eth107-vrf
    {"address": "10.0.2.9/30"},  # fceos5-fceos4-eth107-vrf
    {"address": "172.16.1.101/30"},  # BGP peering local IP resolution test
    {"address": "172.16.1.102/30"},  # BGP peering local IP resolution test
    {"address": "172.81.1.102/30"},  # isolated BGP peering local IP resolution
]
# add more ip addresses
ip_addresses.extend([{"address": f"1.0.10.{i}/32"} for i in range(1, 11)])

vlan_groups = [
    {"name": "VLAN_GROUP_1"},
    {"name": "SYNC_VLANS_GROUP_1", "vid_ranges": [[100, 199]]},
    {"name": "SYNC_VLANS_GROUP_2", "vid_ranges": [[100, 399]]},
    {"name": "SYNC_INTERFACES_GROUP_1", "vid_ranges": [[500, 599]]},
    {"name": "SYNC_INTERFACES_GROUP_2", "vid_ranges": [[500, 699]]},
    {"name": "SYNC_NAMED_VLANS_GROUP_1", "vid_ranges": [[100, 199]]},
]

vlans = [{"name": f"VLAN_{i}", "vid": 100 + i} for i in range(1, 6)]
vlans.extend(
    [
        {"name": "TEST_L1_TRUNK_A", "vid": 110},
        {"name": "TEST_L1_TRUNK_B", "vid": 111},
        {"name": "TEST_L1_ACCESS", "vid": 210},
        {"name": "TEST_L1_SUBIF", "vid": 310},
        {"name": "TEST_L2_TRUNK_A", "vid": 120},
        {"name": "TEST_L2_TRUNK_B", "vid": 121},
        {"name": "TEST_L2_ACCESS", "vid": 220},
        {"name": "TEST_L2_SUBIF", "vid": 320},
        {"name": "TEST_L3_TRUNK_A", "vid": 130},
        {"name": "TEST_L3_TRUNK_B", "vid": 131},
        {"name": "TEST_L3_ACCESS", "vid": 230},
        {"name": "TEST_L3_SUBIF", "vid": 330},
        {"name": "TEST_S1_TRUNK_A", "vid": 410},
        {"name": "TEST_S1_TRUNK_B", "vid": 411},
        {"name": "TEST_S1_ACCESS", "vid": 510},
        {"name": "TEST_S1_SUBIF", "vid": 610},
        {"name": "TEST_S2_TRUNK_A", "vid": 420},
        {"name": "TEST_S2_TRUNK_B", "vid": 421},
        {"name": "TEST_S2_ACCESS", "vid": 520},
        {"name": "TEST_S2_SUBIF", "vid": 620},
        {"name": "VLANNAME1", "vid": 124, "site": {"name": "NORFAB-LAB"}},
        {"name": "VLANNAME2", "vid": 125, "site": {"name": "NORFAB-LAB"}},
        {"name": "VLANNAME3", "vid": 126, "site": {"name": "NORFAB-LAB"}},
        {
            "name": "VLANNAME1",
            "vid": 124,
            "group": {"name": "SYNC_NAMED_VLANS_GROUP_1"},
        },
        {
            "name": "VLANNAME2",
            "vid": 125,
            "group": {"name": "SYNC_NAMED_VLANS_GROUP_1"},
        },
        {
            "name": "VLANNAME3",
            "vid": 126,
            "group": {"name": "SYNC_NAMED_VLANS_GROUP_1"},
        },
    ]
)

# generated lab topology for scale testing
bulk_connection_device_names = [f"bulk-conn-{i:02d}" for i in range(1, 11)]
bulk_connection_pair_link_count = 40
bulk_connection_pairs = [
    (left, right)
    for left in bulk_connection_device_names[:5]
    for right in bulk_connection_device_names[5:]
]

# NFWeb scale-test topology. NetBox owns the odd-ordinal 50-device half; the
# complementary even-ordinal half is committed as static Nornir inventory.
scale_inventory_root = Path(__file__).parent / "nf_inventory_scale"


def load_scale_inventory_file(relative_path):
    """Load one committed NFWeb scale-inventory YAML file."""
    return yaml.safe_load(
        (scale_inventory_root / relative_path).read_text(encoding="utf-8")
    )


scale_fakenos_hosts = load_scale_inventory_file("fakenos/network.yaml")["hosts"]


def scale_interface_name(device, number):
    """Return the platform-native interface name used by the scale inventory."""
    if device["platform"] == "arista_eos":
        return f"Ethernet{number}"
    if device["platform"] == "cisco_xr":
        return f"GigabitEthernet0/0/0/{number}"
    return f"ge-0/0/{number - 1}"


scale_platform_data = {
    "arista_eos": ("Arista", "Arista cEOS"),
    "cisco_xr": ("Cisco", "XVR9000"),
    "juniper_junos": ("Juniper", "vMX"),
}
scale_all_devices = []
for scale_name, scale_host in sorted(
    scale_fakenos_hosts.items(), key=lambda item: item[1]["port"]
):
    scale_role_with_number, scale_site = scale_name.split(".", 1)
    scale_role = re.sub(r"\d+$", "", scale_role_with_number)
    scale_ordinal = scale_host["port"] - 6399
    scale_vendor, scale_model = scale_platform_data[scale_host["platform"]]
    scale_all_devices.append(
        {
            "name": scale_name,
            "platform": scale_host["platform"],
            "vendor": scale_vendor,
            "model": scale_model,
            "role": scale_role,
            "site": scale_site,
            "ordinal": scale_ordinal,
            "port": scale_host["port"],
            "netbox": scale_ordinal % 2 == 1,
        }
    )

scale_devices_by_name = {device["name"]: device for device in scale_all_devices}
scale_netbox_devices = [device for device in scale_all_devices if device["netbox"]]
scale_netbox_device_names = {device["name"] for device in scale_netbox_devices}


def scale_devices_for(role, site=None):
    """Return scale devices for a role and optional site."""
    return [
        device
        for device in scale_all_devices
        if device["role"] == role and (site is None or device["site"] == site)
    ]


scale_links = []
scale_link_ports = defaultdict(int)
scale_link_pairs = set()


def add_scale_link(left, right):
    """Add one deterministic physical link unless it already exists."""
    pair = tuple(sorted((left["name"], right["name"])))
    if pair in scale_link_pairs:
        return
    scale_link_pairs.add(pair)
    scale_link_ports[left["name"]] += 1
    scale_link_ports[right["name"]] += 1
    scale_links.append(
        {
            "source": left["name"],
            "target": right["name"],
            "source_interface": scale_interface_name(
                left, scale_link_ports[left["name"]]
            ),
            "target_interface": scale_interface_name(
                right, scale_link_ports[right["name"]]
            ),
        }
    )


for scale_site in ("site1", "site2"):
    scale_spines = scale_devices_for("spine", scale_site)
    scale_leaves = scale_devices_for("leaf", scale_site)
    scale_dcpe = scale_devices_for("dcpe", scale_site)
    for scale_leaf in scale_leaves:
        for scale_spine in scale_spines:
            add_scale_link(scale_leaf, scale_spine)
    for scale_spine in scale_spines:
        for scale_dcpe_router in scale_dcpe:
            add_scale_link(scale_spine, scale_dcpe_router)

scale_pcore = scale_devices_for("pcore")
scale_rr = scale_devices_for("rr")
scale_dcpe = scale_devices_for("dcpe")
scale_edges = scale_devices_for("edge")
scale_aggs = scale_devices_for("agg")
for scale_index, scale_router in enumerate(scale_pcore):
    add_scale_link(scale_router, scale_pcore[(scale_index + 1) % len(scale_pcore)])
for scale_index in range(0, len(scale_pcore), 2):
    add_scale_link(
        scale_pcore[scale_index],
        scale_pcore[(scale_index + 3) % len(scale_pcore)],
    )
for scale_index, scale_reflector in enumerate(scale_rr):
    for scale_router in scale_pcore[scale_index::2]:
        add_scale_link(scale_reflector, scale_router)
for scale_index, scale_dcpe_router in enumerate(scale_dcpe):
    add_scale_link(scale_dcpe_router, scale_pcore[(scale_index * 2) % len(scale_pcore)])
    add_scale_link(
        scale_dcpe_router,
        scale_pcore[(scale_index * 2 + 3) % len(scale_pcore)],
    )
for scale_index, scale_edge in enumerate(scale_edges):
    add_scale_link(scale_edge, scale_pcore[scale_index % len(scale_pcore)])
    add_scale_link(scale_edge, scale_pcore[(scale_index * 3 + 2) % len(scale_pcore)])
for scale_index, scale_agg in enumerate(scale_aggs):
    add_scale_link(scale_agg, scale_pcore[scale_index % len(scale_pcore)])
    if scale_index % 2 == 0:
        add_scale_link(scale_agg, scale_pcore[(scale_index + 3) % len(scale_pcore)])

for scale_site in ("site5", "site6"):
    scale_site_aggs = scale_devices_for("agg", scale_site)
    scale_site_access = scale_devices_for("access", scale_site)
    for scale_index, scale_agg in enumerate(scale_site_aggs):
        add_scale_link(
            scale_agg, scale_site_aggs[(scale_index + 1) % len(scale_site_aggs)]
        )
    scale_ring = scale_site_access[:10]
    add_scale_link(scale_site_aggs[0], scale_ring[0])
    for scale_left, scale_right in zip(scale_ring, scale_ring[1:]):
        add_scale_link(scale_left, scale_right)
    add_scale_link(scale_ring[-1], scale_site_aggs[1])
    scale_tree = scale_site_access[10:]
    for scale_left_index, scale_right_index in (
        (0, 1),
        (0, 2),
        (1, 3),
        (1, 4),
        (2, 5),
        (5, 6),
        (5, 7),
    ):
        add_scale_link(scale_tree[scale_left_index], scale_tree[scale_right_index])
    add_scale_link(scale_site_aggs[2], scale_tree[0])

scale_netbox_links = [
    link
    for link in scale_links
    if link["source"] in scale_netbox_device_names
    and link["target"] in scale_netbox_device_names
]
scale_provider_names = (
    "provider-internet-01",
    "provider-internet-02",
    "provider-aws",
    "provider-azure",
    "provider-gcp",
    "provider-cloud-exchange",
)
scale_circuits = []
scale_circuit_ports = defaultdict(lambda: 201)
for scale_index, scale_dcpe_router in enumerate(scale_dcpe, start=1):
    scale_router = scale_pcore[(scale_index * 2 + 2) % len(scale_pcore)]
    scale_source_port = scale_circuit_ports[scale_dcpe_router["name"]]
    scale_target_port = scale_circuit_ports[scale_router["name"]]
    scale_circuit_ports[scale_dcpe_router["name"]] += 1
    scale_circuit_ports[scale_router["name"]] += 1
    scale_circuits.append(
        {
            "cid": f"MPLS-DC-{scale_index:03d}",
            "type": "mpls-backbone",
            "source": scale_dcpe_router["name"],
            "target": scale_router["name"],
            "source_interface": scale_interface_name(
                scale_dcpe_router, scale_source_port
            ),
            "target_interface": scale_interface_name(scale_router, scale_target_port),
            "provider": "provider-mpls-backbone",
            "target_managed": True,
        }
    )
for scale_edge_index, scale_edge in enumerate(scale_edges):
    for scale_provider_index in range(3):
        scale_provider = scale_provider_names[
            (scale_edge_index + scale_provider_index * 2) % len(scale_provider_names)
        ]
        scale_circuits.append(
            {
                "cid": f"EDGE-{scale_edge_index + 1:02d}-{scale_provider_index + 1:02d}",
                "type": (
                    "internet-transit"
                    if "internet" in scale_provider
                    else "cloud-connect"
                ),
                "source": scale_edge["name"],
                "target": scale_provider,
                "source_interface": scale_interface_name(
                    scale_edge, 151 + scale_provider_index
                ),
                "target_interface": f"NNI-{scale_edge_index + 1:02d}",
                "provider": scale_provider,
                "target_managed": False,
            }
        )
scale_netbox_circuits = [
    circuit
    for circuit in scale_circuits
    if circuit["source"] in scale_netbox_device_names
    and (
        not circuit["target_managed"] or circuit["target"] in scale_netbox_device_names
    )
]
scale_bgp_pairs = set()


def add_scale_bgp(left, right):
    """Add one symmetric managed BGP pairing."""
    scale_bgp_pairs.add(tuple(sorted((left["name"], right["name"]))))


for scale_link in scale_links:
    scale_left = scale_devices_by_name[scale_link["source"]]
    scale_right = scale_devices_by_name[scale_link["target"]]
    if {scale_left["role"], scale_right["role"]} == {"leaf", "spine"}:
        add_scale_bgp(scale_left, scale_right)
for scale_reflector in scale_rr:
    for scale_client in scale_pcore + scale_dcpe + scale_edges + scale_aggs:
        add_scale_bgp(scale_reflector, scale_client)
add_scale_bgp(scale_rr[0], scale_rr[1])
for scale_site in ("site5", "site6"):
    scale_access_aggs = scale_devices_for("agg", scale_site)[:2]
    for scale_access in scale_devices_for("access", scale_site):
        for scale_agg in scale_access_aggs:
            add_scale_bgp(scale_access, scale_agg)
scale_bgp_peerings = [
    {"source": source, "target": target} for source, target in sorted(scale_bgp_pairs)
]
scale_netbox_bgp_peerings = [
    peering
    for peering in scale_bgp_peerings
    if peering["source"] in scale_netbox_device_names
    and peering["target"] in scale_netbox_device_names
]


tenants.append({"name": "norfab-scale", "slug": "norfab-scale"})
sites.extend(
    [
        {
            "name": site_name,
            "tenant": {"name": "norfab-scale"},
            "region": {"name": "APAC"},
        }
        for site_name in [f"site{index}" for index in range(1, 7)]
    ]
)
scale_roles = ["spine", "leaf", "dcpe", "pcore", "rr", "edge", "agg", "access"]
scale_role_tags = {role: f"scale-{role}" for role in scale_roles}
tags.extend(
    [{"name": "norfab-scale"}]
    + [{"name": scale_role_tags[role]} for role in scale_roles]
)
device_roles.extend(
    [
        {"name": f"Scale{role.title()}", "color": color}
        for role, color in zip(
            scale_roles,
            [
                "673ab7",
                "009688",
                "3f51b5",
                "f44336",
                "9c27b0",
                "ff9800",
                "4caf50",
                "607d8b",
            ],
        )
    ]
)
prefixes.append(
    {
        "prefix": "10.250.0.0/24",
        "description": "NFWeb scale-test loopbacks",
        "tenant": {"slug": "norfab-scale"},
    }
)
ip_addresses.extend(
    [
        {
            "address": f"10.250.0.{device['ordinal']}/32",
            "tenant": {"slug": "norfab-scale"},
        }
        for device in scale_netbox_devices
    ]
)

interfaces = [
    {"name": "loopback0", "device": {"name": "fceos4"}, "type": "virtual"},
    {"name": "loopback0", "device": {"name": "fceos5"}, "type": "virtual"},
    {
        "name": "Port-Channel1",
        "device": {"name": "fceos4"},
        "type": "lag",
        "description": "Main uplink interface",
    },
    {
        "name": "Port-Channel1.101",
        "device": {"name": "fceos4"},
        "type": "virtual",
        "parent": {"name": "Port-Channel1"},
    },
    {
        "name": "ae5",
        "device": {"name": "fceos5"},
        "type": "lag",
        "description": "Main uplink interface",
    },
    {
        "name": "ae5.101",
        "device": {"name": "fceos5"},
        "type": "virtual",
        "parent": {"name": "ae5"},
    },
    {
        "name": "eth101",
        "device": {"name": "fceos4"},
        "type": "1000base-t",
        "mtu": 1500,
        "mode": "tagged",
        "lag": {"name": "Port-Channel1"},
    },
    {
        "name": "eth101",
        "device": {"name": "fceos5"},
        "type": "1000base-t",
        "mtu": 1500,
        "mode": "tagged",
        "lag": {"name": "ae5"},
    },
    # to test get connections where one side is lag subif and other side is main interface
    {
        "name": "Port-Channel2",
        "device": {"name": "fceos4"},
        "type": "lag",
        "description": "Main uplink interface 2",
    },
    {
        "name": "ae6",
        "device": {"name": "fceos5"},
        "type": "lag",
        "description": "Main uplink interface 2",
    },
    {
        "name": "ae6.0",
        "device": {"name": "fceos5"},
        "type": "virtual",
        "parent": {"name": "ae6"},
    },
    {
        "name": "eth102",
        "device": {"name": "fceos4"},
        "type": "1000base-t",
        "mtu": 1500,
        "mode": "tagged",
        "lag": {"name": "Port-Channel2"},
    },
    {
        "name": "eth102",
        "device": {"name": "fceos5"},
        "type": "1000base-t",
        "mtu": 1500,
        "mode": "tagged",
        "lag": {"name": "ae6"},
    },
    # to test get connections where one side is subif and other side is main interface
    {
        "name": "eth103",
        "device": {"name": "fceos4"},
        "type": "1000base-t",
        "mtu": 1500,
    },
    {
        "name": "eth103.0",
        "device": {"name": "fceos4"},
        "type": "virtual",
        "parent": {"name": "eth103"},
    },
    {"name": "eth103", "device": {"name": "fceos5"}, "type": "1000base-t", "mtu": 1500},
    {
        "name": "eth201",
        "device": {"name": "fceos4"},
        "type": "1000base-t",
        "mode": "tagged",
        "tagged_vlans": [102, 103, 104, 105],
        "untagged_vlan": 101,
    },
    {"name": "loopback0", "device": {"name": "ceos1"}, "type": "virtual"},
    {"name": "eth11", "device": {"name": "fceos4"}, "type": "10gbase-x-sfpp"},
    {
        "name": "eth11.123",
        "device": {"name": "fceos4"},
        "type": "virtual",
        "parent": {"name": "eth11"},
    },
    {"name": "eth11", "device": {"name": "fceos5"}, "type": "10gbase-x-sfpp"},
    {
        "name": "eth11.123",
        "device": {"name": "fceos5"},
        "type": "virtual",
        "parent": {"name": "eth11"},
    },
    {"name": "eth30", "device": {"name": "fceos4"}, "type": "10gbase-x-sfpp"},
    # BGP peering interfaces
    {"name": "eth105", "device": {"name": "fceos4"}, "type": "10gbase-x-sfpp"},
    {"name": "eth105", "device": {"name": "fceos5"}, "type": "10gbase-x-sfpp"},
    {"name": "eth106", "device": {"name": "fceos4"}, "type": "10gbase-x-sfpp"},
    {"name": "eth106", "device": {"name": "fceos5"}, "type": "10gbase-x-sfpp"},
    {"name": "eth107", "device": {"name": "fceos4"}, "type": "10gbase-x-sfpp"},
    {"name": "eth107", "device": {"name": "fceos5"}, "type": "10gbase-x-sfpp"},
    {
        "name": "Loopback1001",
        "device": {"name": "fn-ceos-lf-1"},
        "type": "virtual",
        "description": "BGP resolve local IP via peer IP test",
    },
    {
        "name": "Loopback1001",
        "device": {"name": "fn-bgp-lf-1"},
        "type": "virtual",
        "description": "Isolated BGP resolve local IP via peer IP test",
    },
]

# add Containerlab devices interfaces
interfaces.extend(
    [
        {
            "name": intf,
            "device": {"name": host},
            "type": "1000base-t",
        }
        for intf in ["Management0", "Ethernet1", "Ethernet2", "Ethernet3", "Ethernet4"]
        for host in ["ceos-spine-1", "ceos-spine-2"]
    ]
)

# Baseline data read by the Nornir NetBox Jinja filters.
interfaces.append(
    {
        "name": "Loopback0",
        "device": {"name": "ceos-spine-1"},
        "type": "virtual",
        "description": "RID",
    }
)

# add FakeNOS cEOS baseline interfaces
interfaces.extend(
    [
        {
            "name": "Loopback0",
            "device": {"name": host},
            "type": "virtual",
        }
        for host in [
            "fn-ceos-sp-1",
            "fn-ceos-sp-2",
            "fn-ceos-lf-1",
            "fn-ceos-lf-2",
            "fn-ceos-lf-3",
        ]
    ]
)
interfaces.append(
    {
        "name": "Ethernet2",
        "device": {"name": "fn-ceos-sp-1"},
        "type": "1000base-t",
    }
)

# Persistent interfaces owned by TestSyncVlans; tests restore VLAN fields only.
interfaces.extend(
    [
        {
            "name": name,
            "device": {"name": device},
            "type": interface_type,
            "description": "TEST_SYNC_VLANS",
        }
        for device, lag in [
            ("fn-ceos-lf-1", "Port-Channel31"),
            ("fn-ceos-lf-2", "Port-Channel32"),
        ]
        for name, interface_type in [(lag, "lag"), ("Ethernet5", "1000base-t")]
    ]
)

# add FakeNOS interfaces used by VRRP synchronization tests
vrrp_vrf_devices = ("fn-vrrp-vrf-1", "fn-vrrp-vrf-2")
vrrp_interface_vrfs = {
    "Vlan10": "TEST_VRRP_BLUE",
    "Vlan20": "TEST_VRRP_RED",
    "Vlan30": None,
}
interfaces.extend(
    [
        {
            "name": interface_name,
            "device": {"name": device_name},
            "type": interface_type,
            "description": "TEST_VRRP_SYNC",
        }
        for device_name, interface_type, interface_names in [
            (
                "xr1",
                "1000base-t",
                ["GigabitEthernet0/0/0/3", "GigabitEthernet0/0/0/4"],
            ),
            ("xr1", "virtual", ["BVI123"]),
            ("fn-ceos-lf-1", "virtual", ["Vlan250"]),
            ("fn-ceos-lf-2", "virtual", ["Vlan250"]),
        ]
        for interface_name in interface_names
    ]
)
interfaces.extend(
    [
        {
            "name": interface_name,
            "device": {"name": device_name},
            "type": "virtual",
            "vrf": {"name": vrf_name} if vrf_name else None,
            "description": "TEST_VRRP_SYNC",
        }
        for device_name in vrrp_vrf_devices
        for interface_name, vrf_name in vrrp_interface_vrfs.items()
    ]
)

vrrp_groups = [
    {
        "name": f"fn-vrrp-vrf-1_{interface_name}_VRRP20",
        "protocol": "vrrp3",
        "group_id": 20,
        "assignments": [
            {"device": device_name, "interface": interface_name, "priority": 100}
            for device_name in vrrp_vrf_devices
        ],
    }
    for interface_name in vrrp_interface_vrfs
]
ip_addresses.extend(
    [
        {
            "address": "198.19.238.1/24",
            "status": "active",
            "role": "vrrp",
            "fhrp_group": {"name": group["name"]},
        }
        for group in vrrp_groups
    ]
)


# add more interfaces
interfaces.extend(
    [
        {
            "name": f"eth{i}",
            "device": {"name": "fceos4"},
            "type": "1000base-t",
            "mtu": 1500,
            "mode": "tagged",
            "description": f"Interface {i} description",
        }
        for i in range(1, 11)
    ]
)
interfaces.extend(
    [
        {
            "name": f"eth{i}",
            "device": {"name": "fceos5"},
            "type": "1000base-t",
            "mtu": 1500,
            "mode": "tagged",
            "description": f"Interface {i} description",
        }
        for i in range(1, 11)
    ]
)
# add sub-interfaces
interfaces.extend(
    [
        {
            "name": f"eth{i}.1{i}",
            "device": {"name": "fceos4"},
            "type": "virtual",
            "mtu": 1500,
            "mode": "tagged",
            "parent": {"name": f"eth{i}"},
            "description": f"Sub-Interface {i} description",
        }
        for i in range(1, 11)
    ]
)

# append 1000base-t interfaces for generated 10-device, 1000-connection topology
interfaces.extend(
    [
        {
            "name": f"eth{pair_index * bulk_connection_pair_link_count + link_index:04d}",
            "device": {"name": endpoint_device},
            "type": "1000base-t",
            "mtu": 1500,
        }
        for pair_index, (left_device, right_device) in enumerate(
            bulk_connection_pairs, start=1
        )
        for link_index in range(1, bulk_connection_pair_link_count + 1)
        for endpoint_device in (left_device, right_device)
    ]
)

# Add loopbacks and topology endpoints for the 50 NetBox-backed scale devices.
interfaces.extend(
    [
        {
            "name": "Loopback0",
            "device": {"name": device["name"]},
            "type": "virtual",
            "description": "NFWeb scale-test router ID",
        }
        for device in scale_netbox_devices
    ]
)
scale_netbox_connection_endpoints = [
    (
        scale_devices_by_name[link["source"]],
        link["source_interface"],
        scale_devices_by_name[link["target"]],
        link["target_interface"],
    )
    for link in scale_netbox_links
]
# Keep one concrete endpoint mismatch between NetBox and Nornir/LLDP.
if scale_netbox_connection_endpoints:
    left, _, right, right_interface = scale_netbox_connection_endpoints[-1]
    scale_netbox_connection_endpoints[-1] = (
        left,
        scale_interface_name(left, 999),
        right,
        right_interface,
    )

interfaces.extend(
    [
        {
            "name": interface_name,
            "device": {"name": device["name"]},
            "type": "10gbase-x-sfpp",
            "mtu": 1500,
            "description": "NFWeb scale-test topology link",
        }
        for device, interface_name in {
            (endpoint_device["name"], endpoint_interface): (
                endpoint_device,
                endpoint_interface,
            )
            for left, left_interface, right, right_interface in scale_netbox_connection_endpoints
            for endpoint_device, endpoint_interface in (
                (left, left_interface),
                (right, right_interface),
            )
        }.values()
    ]
)

interfaces.extend(
    [
        {
            "name": interface_name,
            "device": {"name": device["name"]},
            "type": "10gbase-x-sfpp",
            "mtu": 1500,
            "description": "NFWeb scale-test circuit endpoint",
        }
        for device, interface_name in {
            (device["name"], interface_name): (device, interface_name)
            for circuit in scale_netbox_circuits
            for device, interface_name in (
                (
                    scale_devices_by_name[circuit["source"]],
                    circuit["source_interface"],
                ),
                *(
                    [
                        (
                            scale_devices_by_name[circuit["target"]],
                            circuit["target_interface"],
                        )
                    ]
                    if circuit["target_managed"]
                    else []
                ),
            )
        }.values()
    ]
)

# Seed MAC addresses used by get_connections tests.
mac_addresses = [
    {
        "mac_address": "00:11:22:33:44:01",
        "device": "fceos4",
        "interface": "eth101",
    },
    {
        "mac_address": "00:11:22:33:44:02",
        "device": "fceos4",
        "interface": "Port-Channel1.101",
    },
    {
        "mac_address": "00:11:22:33:44:03",
        "device": "fceos4",
        "interface": "Port-Channel1",
    },
    {
        "mac_address": "00:11:22:33:44:04",
        "device": "fceos5",
        "interface": "eth103",
    },
    {
        "mac_address": "00:11:22:33:44:05",
        "device": "fceos5",
        "interface": "eth103",
    },
    {
        "mac_address": "00:11:22:33:44:06",
        "device": "fceos4",
        "interface": "eth11.123",
    },
]

power_outlet_ports = [
    {"name": "PowerOutlet-1", "device": {"name": "fceos4"}, "type": "iec-60320-c5"},
    {"name": "PowerOutlet-2", "device": {"name": "fceos4"}, "type": "iec-60320-c5"},
]

power_ports = [
    {"name": "PowerPort-1", "device": {"name": "fceos5"}, "type": "iec-60320-c6"},
    {"name": "PowerPort-2", "device": {"name": "fceos5"}, "type": "iec-60320-c6"},
]

inventory_items_roles = [
    {"name": "Transceiver", "slug": "transceiver", "color": "ff0000"}
]

inventory_items = [
    {
        "name": "SFP-1G-T",
        "device": {"name": "fceos4"},
        "manufacturer": {"name": "Cisco"},
        "role": {"slug": "transceiver"},
        "component_type": "dcim.interface",
        "component": {"name": "eth1"},
    },
    {
        "name": "SFP-1G-T",
        "device": {"name": "fceos4"},
        "manufacturer": {"name": "Cisco"},
        "role": {"slug": "transceiver"},
        "component_type": "dcim.interface",
        "component": {"name": "eth3"},
    },
]

# add Containerlab devices interfaces inventory items
inventory_items.extend(
    [
        {
            "name": "SFP-1G-T",
            "device": {"name": host},
            "manufacturer": {"name": "Cisco"},
            "role": {"slug": "transceiver"},
            "component_type": "dcim.interface",
            "component": {"name": intf},
        }
        for intf in ["Ethernet1", "Ethernet2"]
        for host in ["ceos-spine-1", "ceos-spine-2"]
    ]
)

console_server_ports = [
    {"name": "ConsoleServerPort1", "device": {"name": "fceos5"}},
    {"name": "ConsoleServerPort2", "device": {"name": "fceos5"}},
]

console_ports = [
    {"name": "ConsolePort1", "device": {"name": "fceos4"}},
    {"name": "ConsolePort2", "device": {"name": "fceos4"}},
]

vrfs = [
    {"name": "MGMT"},
    {"name": "CUST1-Flinch34"},
    {"name": "OOB_CTRL"},
    {"name": "Signalling"},
    {"name": "Voice"},
    {"name": "VRF1"},
    {"name": "TEST_BGP_VRF"},
    {"name": "TEST_VRRP_BLUE", "description": "TEST_VRRP_SYNC"},
    {"name": "TEST_VRRP_RED", "description": "TEST_VRRP_SYNC"},
]

ip_adress_to_devices = [
    {
        "address": "1.0.1.4/32",
        "interface": "loopback0",
        "device": "fceos4",
        "role": "loopback",
        "primary_device_ip": True,
    },
    {
        "address": "1.0.1.5/32",
        "interface": "loopback0",
        "device": "fceos5",
        "role": "loopback",
        "primary_device_ip": True,
    },
    {
        "address": "1.0.100.1/32",
        "interface": "eth1.11",
        "device": "fceos4",
        "vrf": {"name": vrfs[1]["name"]},
    },
    {
        "address": "10.0.0.1/30",
        "interface": "eth11.123",
        "device": "fceos4",
        "vrf": {"name": "MGMT"},
    },
    {
        "address": "10.0.0.2/30",
        "interface": "eth11.123",
        "device": "fceos5",
        "vrf": {"name": "MGMT"},
    },
    {
        "address": "10.0.1.1/30",
        "interface": "eth11",
        "device": "fceos4",
        "vrf": {"name": "OOB_CTRL"},
    },
    {
        "address": "10.0.1.2/30",
        "interface": "eth11",
        "device": "fceos5",
        "vrf": {"name": "OOB_CTRL"},
    },
    # BGP peering IP assignments
    {
        "address": "10.0.2.1/30",
        "interface": "eth105",
        "device": "fceos4",
    },
    {
        "address": "10.0.2.2/30",
        "interface": "eth105",
        "device": "fceos5",
    },
    {
        "address": "10.0.2.4/31",
        "interface": "eth106",
        "device": "fceos4",
    },
    {
        "address": "10.0.2.5/31",
        "interface": "eth106",
        "device": "fceos5",
    },
    {
        "address": "10.0.2.9/30",
        "interface": "eth107",
        "device": "fceos4",
        "vrf": {"name": "TEST_BGP_VRF"},
    },
    {
        "address": "10.0.2.10/30",
        "interface": "eth107",
        "device": "fceos5",
        "vrf": {"name": "TEST_BGP_VRF"},
    },
    {
        "address": "172.16.1.102/30",
        "interface": "Loopback1001",
        "device": "fn-ceos-lf-1",
    },
    {
        "address": "172.81.1.102/30",
        "interface": "Loopback1001",
        "device": "fn-bgp-lf-1",
    },
]
# associate IP addresses to subinterfaces
ip_adress_to_devices.extend(
    [
        {
            "address": f"1.0.10.{i}/32",
            "interface": f"eth{i}.1{i}",
            "device": "fceos4",
            "vrf": {"name": vrfs[min(i, 4)]["name"]},
        }
        for i in range(1, 11)
    ]
)
ip_adress_to_devices.extend(
    [
        {
            "address": f"10.250.0.{device['ordinal']}/32",
            "interface": "Loopback0",
            "device": device["name"],
            "primary_device_ip": True,
        }
        for device in scale_netbox_devices
    ]
)

# RIR (Regional Internet Registry) data
rirs = [
    {
        "name": "lab",
        "slug": "lab",
        "is_private": True,
        "description": "Lab RIR for private ASN and IP space",
    },
]

# Custom fields data
custom_fields = [
    {
        "name": "norfab_design_device_ip",
        "label": "Design Device IP",
        "type": "object",
        "object_types": ["dcim.device"],
        "related_object_type": "ipam.ipaddress",
        "description": "Persistent IP reference for design deployment tests",
    },
    {
        "name": "norfab_design_device_ips",
        "label": "Design Device IPs",
        "type": "multiobject",
        "object_types": ["dcim.device"],
        "related_object_type": "ipam.ipaddress",
        "description": "Persistent IP references for design deployment tests",
    },
    {
        "name": "norfab_create_vlan_sites",
        "label": "NorFab Create VLAN Sites",
        "type": "multiobject",
        "description": "Site references used by create_vlan tests",
        "object_types": ["ipam.vlan"],
        "related_object_type": "dcim.site",
    },
    {
        "name": "norfab_acme_site",
        "label": "ACME Site",
        "type": "object",
        "description": "Site referenced by ACME design ASN, VLAN, and prefix records",
        "object_types": ["ipam.asn", "ipam.vlan", "ipam.prefix"],
        "related_object_type": "dcim.site",
    },
    {
        "name": "norfab_acme_sites",
        "label": "ACME Sites",
        "type": "multiobject",
        "description": "Sites referenced by ACME design ASN, VLAN, and prefix records",
        "object_types": ["ipam.asn", "ipam.vlan", "ipam.prefix"],
        "related_object_type": "dcim.site",
    },
    {
        "name": "norfab_crud_test_text",
        "label": "NorFab CRUD Test Text",
        "type": "text",
        "description": "Text field for generic CRUD update tests",
        "object_types": ["dcim.device"],
        "related_object_type": None,
    },
    {
        "name": "vrf",
        "label": "VRF",
        "type": "object",
        "description": "VRF associated with a BGP peering",
        "object_types": ["netbox_bgp.bgpsession"],
        "related_object_type": "ipam.vrf",
    },
    {
        "name": "devices",
        "label": "Devices",
        "type": "multiobject",
        "description": "Devices on which a VRF or BGP community is configured",
        "object_types": ["ipam.vrf", "ipam.routetarget", "netbox_bgp.community"],
        "related_object_type": "dcim.device",
    },
    {
        "name": "vrf_devices",
        "label": "VRF Devices",
        "type": "multiobject",
        "description": "Alternate device association field for VRF sync tests",
        "object_types": ["ipam.vrf"],
        "related_object_type": "dcim.device",
    },
    {
        "name": "rpl_import_ipv4",
        "label": "IPv4 Import Routing Policies",
        "type": "multiobject",
        "description": "IPv4 import routing policies associated with a VRF",
        "object_types": ["ipam.vrf"],
        "related_object_type": "netbox_bgp.routingpolicy",
    },
    {
        "name": "rpl_import_ipv6",
        "label": "IPv6 Import Routing Policies",
        "type": "multiobject",
        "description": "IPv6 import routing policies associated with a VRF",
        "object_types": ["ipam.vrf"],
        "related_object_type": "netbox_bgp.routingpolicy",
    },
    {
        "name": "rpl_export_ipv4",
        "label": "IPv4 Export Routing Policies",
        "type": "multiobject",
        "description": "IPv4 export routing policies associated with a VRF",
        "object_types": ["ipam.vrf"],
        "related_object_type": "netbox_bgp.routingpolicy",
    },
    {
        "name": "rpl_export_ipv6",
        "label": "IPv6 Export Routing Policies",
        "type": "multiobject",
        "description": "IPv6 export routing policies associated with a VRF",
        "object_types": ["ipam.vrf"],
        "related_object_type": "netbox_bgp.routingpolicy",
    },
    {
        "name": "community_name",
        "label": "Community Name",
        "type": "longtext",
        "description": "Live BGP community-set names",
        "object_types": ["ipam.routetarget", "netbox_bgp.community"],
        "related_object_type": None,
    },
    {
        "name": "community_aliases",
        "label": "Community Aliases",
        "type": "longtext",
        "description": "Alternate live BGP community-set names",
        "object_types": ["ipam.routetarget", "netbox_bgp.community"],
        "related_object_type": None,
    },
    {
        "name": "community_devices",
        "label": "Community Devices",
        "type": "multiobject",
        "description": "Alternate device association field for BGP community sync tests",
        "object_types": ["ipam.routetarget", "netbox_bgp.community"],
        "related_object_type": "dcim.device",
    },
]

# BGP peer groups data
bgp_peer_groups = [
    {
        "name": "TEST_BGP_PEER_GROUP_1",
        "description": "Test BGP peer group 1 for standard peerings",
    },
    {
        "name": "TEST_BGP_PEER_GROUP_2",
        "description": "Test BGP peer group 2 for VRF peerings",
    },
    {
        "name": "NORFAB_SCALE_TOPOLOGY",
        "description": "NFWeb scale-test fabric, route-reflector, and access sessions",
    },
]

# BGP ASN (Autonomous System Numbers) data
bgp_asns = [
    {
        "asn": 65100,
        "description": "BGP ASN for fceos4",
        "rir": "lab",
    },
    {
        "asn": 65101,
        "description": "BGP ASN for fceos5",
        "rir": "lab",
    },
    {
        "asn": 65000,
        "description": "NFWeb scale-test fabric ASN",
        "rir": "lab",
    },
    {
        "asn": 65150,
        "description": "NFWeb scale-test peer ASN",
        "rir": "lab",
    },
]

# BGP peerings data
bgp_peerings = [
    {
        "name": "fceos4-fceos5-eth105",
        "description": "BGP peering between fceos4 and fceos5 on eth105",
        "device": "fceos4",
        "device_a": "fceos4",
        "ip_a": "10.0.2.1/30",
        "local_as": 65100,
        "device_b": "fceos5",
        "ip_b": "10.0.2.2/30",
        "remote_as": 65101,
        "status": "active",
        "peer_group": "TEST_BGP_PEER_GROUP_1",
        "tenant": "SALTNORNIR",
        "site": "SALTNORNIR-LAB",
    },
    {
        "name": "fceos5-fceos4-eth105",
        "description": "BGP peering between fceos5 and fceos4 on eth105",
        "device": "fceos5",
        "device_a": "fceos5",
        "ip_a": "10.0.2.2/30",
        "local_as": 65101,
        "device_b": "fceos4",
        "ip_b": "10.0.2.1/30",
        "remote_as": 65100,
        "status": "active",
        "peer_group": "TEST_BGP_PEER_GROUP_1",
        "tenant": "SALTNORNIR",
        "site": "SALTNORNIR-LAB",
    },
    {
        "name": "fceos4-fceos5-eth106",
        "description": "BGP peering between fceos4 and fceos5 on eth106",
        "device": "fceos4",
        "device_a": "fceos4",
        "ip_a": "10.0.2.4/31",
        "local_as": 65100,
        "device_b": "fceos5",
        "ip_b": "10.0.2.5/31",
        "remote_as": 65101,
        "status": "active",
        "peer_group": None,
        "tenant": "SALTNORNIR",
        "site": "SALTNORNIR-LAB",
    },
    {
        "name": "fceos5-fceos4-eth106",
        "description": "BGP peering between fceos5 and fceos4 on eth106",
        "device": "fceos5",
        "device_a": "fceos5",
        "ip_a": "10.0.2.5/31",
        "local_as": 65101,
        "device_b": "fceos4",
        "ip_b": "10.0.2.4/31",
        "remote_as": 65100,
        "status": "active",
        "peer_group": None,
        "tenant": "SALTNORNIR",
        "site": "SALTNORNIR-LAB",
    },
    {
        "name": "fceos4-fceos5-eth107-vrf",
        "description": "BGP peering between fceos4 and fceos5 on eth107 in TEST_BGP_VRF",
        "device": "fceos4",
        "device_a": "fceos4",
        "ip_a": "10.0.2.8/30",
        "local_as": 65100,
        "device_b": "fceos5",
        "ip_b": "10.0.2.9/30",
        "remote_as": 65101,
        "status": "active",
        "peer_group": "TEST_BGP_PEER_GROUP_2",
        "vrf": "TEST_BGP_VRF",
        "tenant": "SALTNORNIR",
        "site": "SALTNORNIR-LAB",
    },
    {
        "name": "fceos5-fceos4-eth107-vrf",
        "description": "BGP peering between fceos5 and fceos4 on eth107 in TEST_BGP_VRF",
        "device": "fceos5",
        "device_a": "fceos5",
        "ip_a": "10.0.2.9/30",
        "local_as": 65101,
        "device_b": "fceos4",
        "ip_b": "10.0.2.8/30",
        "remote_as": 65100,
        "status": "active",
        "peer_group": "TEST_BGP_PEER_GROUP_2",
        "vrf": "TEST_BGP_VRF",
        "tenant": "SALTNORNIR",
        "site": "SALTNORNIR-LAB",
    },
]
bgp_peerings.extend(
    [
        {
            "name": f"{left['name']}-{right['name']}-loopbacks",
            "description": "NFWeb scale-test designed BGP session",
            "device": left["name"],
            "device_a": left["name"],
            "ip_a": f"10.250.0.{left['ordinal']}/32",
            "local_as": 65000,
            "device_b": right["name"],
            "ip_b": f"10.250.0.{right['ordinal']}/32",
            "remote_as": 65150,
            "status": "active",
            "peer_group": "NORFAB_SCALE_TOPOLOGY",
            "tenant": "norfab-scale",
            "site": left["site"],
        }
        for peering in scale_netbox_bgp_peerings
        for left, right in [
            (
                scale_devices_by_name[peering["source"]],
                scale_devices_by_name[peering["target"]],
            )
        ]
    ]
)

# create interface connections
# supported teminaton types - "dcim.consoleport", "dcim.interface", "dcim.consoleserverport" etc.
connections = [
    # breakout cables
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth1",
                "termination_type": "dcim.interface",
            },
            {
                "device": "fceos4",
                "interface": "eth10",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth1",
                "termination_type": "dcim.interface",
            },
            {
                "device": "fceos5",
                "interface": "eth10",
                "termination_type": "dcim.interface",
            },
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth2",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth9",
                "termination_type": "dcim.interface",
            },
            {
                "device": "fceos5",
                "interface": "eth2",
                "termination_type": "dcim.interface",
            },
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth8",
                "termination_type": "dcim.interface",
            },
            {
                "device": "fceos4",
                "interface": "eth9",
                "termination_type": "dcim.interface",
            },
            {
                "device": "fceos4",
                "interface": "eth3",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth3",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    # point to point interface connections
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth4",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth4",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth6",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth6",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "ceos-spine-1",
                "interface": "Ethernet1",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "ceos-spine-2",
                "interface": "Ethernet1",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth102",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth102",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth103",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth103",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
    },
    # patch panel connections
    {
        "type": "smf",
        "a_terminations": [
            {
                "device": "PatchPanel-1",
                "interface": "RearPortTrunk1",
                "termination_type": "dcim.rearport",
            },
        ],
        "b_terminations": [
            {
                "device": "PatchPanel-2",
                "interface": "RearPortTrunk1",
                "termination_type": "dcim.rearport",
            }
        ],
        "status": "planned",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "smf",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth7",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "PatchPanel-1",
                "interface": "FrontPort1",
                "termination_type": "dcim.frontport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "smf",
        "a_terminations": [
            {
                "device": "fceos5",
                "interface": "eth7",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "PatchPanel-2",
                "interface": "FrontPort1",
                "termination_type": "dcim.frontport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "smf",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "eth30",
                "termination_type": "dcim.interface",
            },
        ],
        "b_terminations": [
            {
                "device": "PatchPanel-1",
                "interface": "FrontPort8",
                "termination_type": "dcim.frontport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    # console connections
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "ConsolePort1",
                "termination_type": "dcim.consoleport",
            }
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "ConsoleServerPort1",
                "termination_type": "dcim.consoleserverport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "cat6a",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "ConsolePort2",
                "termination_type": "dcim.consoleport",
            }
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "ConsoleServerPort2",
                "termination_type": "dcim.consoleserverport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    # power connections
    {
        "type": "power",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "PowerOutlet-1",
                "termination_type": "dcim.poweroutlet",
            }
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "PowerPort-1",
                "termination_type": "dcim.powerport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    {
        "type": "power",
        "a_terminations": [
            {
                "device": "fceos4",
                "interface": "PowerOutlet-2",
                "termination_type": "dcim.poweroutlet",
            }
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "PowerPort-2",
                "termination_type": "dcim.powerport",
            }
        ],
        "status": "connected",
        "tenant": {"slug": "saltnornir"},
    },
    # circuit cables
    {
        "type": "smf",
        "a_terminations": [
            {
                "device": "PatchPanel-1",
                "interface": "FrontPort6",
                "termination_type": "dcim.frontport",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos4",
                "interface": "eth11",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
    },
    {
        "type": "smf",
        "a_terminations": [
            {
                "device": "PatchPanel-3",
                "interface": "FrontPort6",
                "termination_type": "dcim.frontport",
            },
        ],
        "b_terminations": [
            {
                "device": "fceos5",
                "interface": "eth11",
                "termination_type": "dcim.interface",
            }
        ],
        "status": "connected",
    },
]

# append 1000 simple point-to-point connections (single port A to single port B)
connections.extend(
    [
        {
            "type": "cat6a",
            "a_terminations": [
                {
                    "device": left_device,
                    "interface": f"eth{pair_index * bulk_connection_pair_link_count + link_index:04d}",
                    "termination_type": "dcim.interface",
                }
            ],
            "b_terminations": [
                {
                    "device": right_device,
                    "interface": f"eth{pair_index * bulk_connection_pair_link_count + link_index:04d}",
                    "termination_type": "dcim.interface",
                }
            ],
            "status": "connected",
            "tenant": {"slug": "saltnornir"},
        }
        for pair_index, (left_device, right_device) in enumerate(
            bulk_connection_pairs, start=1
        )
        for link_index in range(1, bulk_connection_pair_link_count + 1)
    ]
)

connections.extend(
    [
        {
            "type": "smf",
            "a_terminations": [
                {
                    "device": left["name"],
                    "interface": left_interface,
                    "termination_type": "dcim.interface",
                }
            ],
            "b_terminations": [
                {
                    "device": right["name"],
                    "interface": right_interface,
                    "termination_type": "dcim.interface",
                }
            ],
            "status": "connected",
            "tenant": {"slug": "norfab-scale"},
        }
        for left, left_interface, right, right_interface in scale_netbox_connection_endpoints
    ]
)

devices = [
    {
        "name": "fceos4",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R101"},
        "position": 40,
        "face": "front",
        "serial": "FNS123451",
        "asset_tag": "UUID-123451",
        "tags": [{"name": "nrp3"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "domain_name": "lab.io",
            "lo0_ip": "1.0.1.4",
            "syslog_servers": ["10.0.0.3", "10.0.0.4"],
            "secrets": {
                "bgp": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/BGP/peers_pass",
                "secret1": f"nb://{NB_SECRETS_PLUGIN}/fceos4/SaltSecrets/secret1",
                "secret2": f"nb://{NB_SECRETS_PLUGIN}/SaltSecrets/secret2",
                "secret3": f"nb://{NB_SECRETS_PLUGIN}/secret3",
                "secret4": "nb://secret4",
            },
            "norfab": {
                "containerlab": {
                    "image": "ceosimage:4.30.0F",
                    "interfaces_rename": [
                        {"find": "Ethernet", "replace": "eth", "use_regex": False}
                    ],
                    "kind": "ceos",
                }
            },
        },
    },
    {
        "name": "fceos5",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R201"},
        "position": 40,
        "face": "front",
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "platform": "arista_eos",
                "hostname": "10.0.1.10",
                "port": "6002",
                "username": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SaltNornirCreds/username",
                "password": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SaltNornirCreds/password",
            },
            "norfab": {
                "containerlab": {
                    "image": "ceosimage:4.30.0F",
                    "interfaces_rename": [
                        {"find": "Ethernet", "replace": "eth", "use_regex": False}
                    ],
                    "kind": "ceos",
                }
            },
        },
    },
    {
        "name": "keymaster-1",
        "device_type": {"slug": slugify("KeyMaster")},
        "device_role": {"name": "KeyMaster"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
    },
    {
        "name": "nrp3",
        "device_type": {"slug": slugify("Salt-Nornir-Proxy-Minion")},
        "device_role": {"name": "ProxyMinion"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "local_context_data": {
            "proxy": {"proxy_always_alive": True},
            "hosts": {
                "fceos6": {
                    "hostname": "1.2.3.4",
                    "platform": "arista_eos",
                    "port": "22",
                    "username": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SaltNornirCreds/username",
                    "password": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SaltNornirCreds/password",
                    "data": {
                        "secrets": [
                            {
                                "bgp": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/BGP/peers_pass"
                            },
                            {
                                "snmp": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SNMP/community"
                            },
                            f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/OSPF/hello_secret",
                        ]
                    },
                },
                "fceos7": {
                    "hostname": "1.2.3.5",
                    "platform": "arista_eos",
                    "port": "22",
                    "username": "nornir",
                    "password": "nornir",
                    "data": {
                        "bgp": {
                            "peers": [
                                {
                                    "bgp_peer_secret": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/BGP_PEERS/10.0.1.1"
                                },
                                {
                                    "bgp_peer_secret": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/BGP_PEERS/10.0.1.2"
                                },
                                {
                                    "bgp_peer_secret": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/BGP_PEERS/10.0.1.3"
                                },
                            ]
                        }
                    },
                },
                "fceos8": {},
            },
            "foo": "bar",
            "nrp3_foobar_key": "nb://nrp3_foobar_key_secret",
            "nornir": {
                "actions": {
                    "foobar": {
                        "function": "nr.cli",
                        "args": ["show clock"],
                        "description": "test action",
                    }
                }
            },
        },
    },
    {
        "name": "ceos1",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R201"},
        "position": 41,
        "face": "front",
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "secrets_test": {"OSPF_KEY": f"nb://{NB_SECRETS_PLUGIN}/OSPF/hello_secret"},
            "nornir": {
                "hostname": "10.0.1.4",
            },
            "dns_servers": ["1.2.3.4", "8.8.8.8"],
            "norfab": {
                "containerlab": {
                    "interfaces_rename": [
                        {"find": "Ethernet", "replace": "eth", "use_regex": False}
                    ],
                    "kind": "ceos",
                }
            },
        },
    },
    {
        "name": "fceos8",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R201"},
        "position": 8,
        "face": "front",
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "platform": "arista_eos",
                "hostname": "10.0.1.10",
                "port": "6008",
                "username": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SaltNornirCreds/username",
                "password": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SaltNornirCreds/password",
            }
        },
    },
    {
        "name": "iosxr1",
        "device_type": {"slug": slugify("XVR9000")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R201"},
        "position": 31,
        "face": "front",
        "platform": {"name": "cisco_xr"},
        "local_context_data": {
            "nornir": {"platform": "cisco_xr", "hostname": "sandbox-iosxr-1.cisco.com"}
        },
    },
    {
        "name": "fakenos-iosxr1",
        "device_type": {"slug": slugify("XVR9000")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R201"},
        "position": 32,
        "face": "front",
        "platform": {"name": "cisco_xr"},
        "serial": "OLD-FAKENOS-CHASSIS",
    },
    {
        "name": "xr1",
        "device_type": {"slug": slugify("XVR9000")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "platform": {"name": "cisco_xr"},
    },
    {
        "name": "PatchPanel-1",
        "device_type": {"slug": slugify("24-port-lc-patch-panel")},
        "device_role": {"name": "PatchPanel"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R101"},
        "position": 41,
        "face": "front",
    },
    {
        "name": "PatchPanel-2",
        "device_type": {"slug": slugify("24-port-lc-patch-panel")},
        "device_role": {"name": "PatchPanel"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB"},
        "rack": {"name": "R201"},
        "position": 42,
        "face": "front",
    },
    {
        "name": "PatchPanel-3",
        "device_type": {"slug": slugify("24-port-lc-patch-panel")},
        "device_role": {"name": "PatchPanel"},
        "tenant": {"name": "SALTNORNIR"},
        "site": {"name": "SALTNORNIR-LAB2"},
        "rack": {"name": "R401"},
        "position": 41,
        "face": "front",
    },
    {
        "name": "ceos-spine-1",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "rack": {"name": "R123"},
        "position": 40,
        "face": "front",
        "serial": "FNS12345678",
        "asset_tag": "UUID-FNS12345678",
        "tags": [{"name": "nornir-worker-1"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "domain_name": "norfablab.io",
            "nornir": {"hostname": "192.168.4.130", "port": 2200},
            "norfab": {
                "containerlab": {
                    "image": "ceosimage:4.30.0F",
                    "interfaces_rename": [
                        {"find": "Ethernet", "replace": "eth", "use_regex": False}
                    ],
                    "kind": "ceos",
                }
            },
        },
    },
    {
        "name": "ceos-spine-2",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "rack": {"name": "R123"},
        "position": 41,
        "face": "front",
        "serial": "FNS123456789",
        "asset_tag": "UUID-FNS123456789",
        "tags": [{"name": "nornir-worker-1"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "domain_name": "norfablab.io",
            "nornir": {"hostname": "192.168.4.130", "port": 2201},
            "norfab": {
                "containerlab": {
                    "image": "ceosimage:4.30.0F",
                    "interfaces_rename": [
                        {"find": "Ethernet", "replace": "eth", "use_regex": False}
                    ],
                    "kind": "ceos",
                }
            },
        },
    },
    {
        "name": "ceos-leaf-1",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-1"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
    },
    {
        "name": "ceos-leaf-2",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-1"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
    },
    {
        "name": "ceos-leaf-3",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-1"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
    },
    {
        "name": "fn-ceos-sp-1",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "rack": {"name": "R123"},
        "position": 42,
        "face": "front",
        "serial": "FN-FNS12345678",
        "asset_tag": "FN-UUID-FNS12345678",
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "domain_name": "norfablab.io",
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6200,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-ceos-sp-2",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "rack": {"name": "R123"},
        "position": 39,
        "face": "front",
        "serial": "FN-FNS123456789",
        "asset_tag": "FN-UUID-FNS123456789",
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "domain_name": "norfablab.io",
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6201,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-bgp-sp-1",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "serial": "FN-BGP-SP-1",
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6230,
                "username": "nornir",
                "password": "nornir",
            }
        },
    },
    {
        "name": "fn-bgp-sp-2",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "serial": "FN-BGP-SP-2",
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6231,
                "username": "nornir",
                "password": "nornir",
            }
        },
    },
    {
        "name": "fn-bgp-community-unreachable",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "serial": "FN-BGP-COMMUNITY-UNREACHABLE",
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6298,
                "username": "nornir",
                "password": "nornir",
            }
        },
    },
    {
        "name": "fn-ceos-lf-1",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6202,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-ceos-lf-2",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6203,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-ceos-lf-3",
        "device_type": {"slug": slugify("Arista cEOS")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "arista_eos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6204,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-junos-1",
        "device_type": {"slug": slugify("vMX")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "juniper_junos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6205,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-junos-2",
        "device_type": {"slug": slugify("vMX")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "juniper_junos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6206,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
    {
        "name": "fn-junos-3",
        "device_type": {"slug": slugify("vMX")},
        "device_role": {"name": "VirtualRouter"},
        "tenant": {"name": "NORFAB"},
        "site": {"name": "NORFAB-LAB"},
        "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
        "platform": {"name": "juniper_junos"},
        "local_context_data": {
            "nornir": {
                "hostname": "127.0.0.1",
                "port": 6207,
                "username": "nornir",
                "password": "nornir",
            },
        },
    },
]
devices.extend(
    [
        {
            "name": device_name,
            "device_type": {"slug": slugify("Arista cEOS")},
            "device_role": {"name": "VirtualRouter"},
            "tenant": {"name": "NORFAB"},
            "site": {"name": "NORFAB-LAB"},
            "description": "TEST_VRRP_SYNC",
            "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
            "platform": {"name": "arista_eos"},
            "local_context_data": {
                "nornir": {
                    "hostname": "127.0.0.1",
                    "port": 6286 + index,
                    "username": "nornir",
                    "password": "nornir",
                }
            },
        }
        for index, device_name in enumerate(vrrp_vrf_devices)
    ]
)

devices.extend(
    [
        {
            "name": device["name"],
            "device_type": {"slug": slugify(device["model"])},
            "device_role": {"name": f"Scale{device['role'].title()}"},
            "tenant": {"name": "norfab-scale"},
            "site": {"name": device["site"]},
            "serial": f"NFWEB-SCALE-{device['ordinal']:03d}",
            "asset_tag": f"NFWEB-SCALE-{device['ordinal']:03d}",
            "tags": [
                {"name": "norfab-scale"},
                {"name": scale_role_tags[device["role"]]},
            ],
            "platform": {"name": device["platform"]},
            "local_context_data": {
                "nornir": {
                    "hostname": "127.0.0.1",
                    "port": 6400 + device["ordinal"] - 1,
                    "username": "nornir",
                    "password": "nornir",
                    "groups": [
                        f"scale_{'eos' if device['platform'] == 'arista_eos' else 'xr' if device['platform'] == 'cisco_xr' else 'junos'}"
                    ],
                    "data": {
                        "role": device["role"],
                        "site": device["site"],
                        "status": "active",
                        "manufacturer": device["vendor"],
                        "device_type": device["model"],
                        "tags": [
                            "norfab-scale",
                            scale_role_tags[device["role"]],
                        ],
                        "primary_ip": f"10.250.0.{device['ordinal']}/32",
                    },
                }
            },
        }
        for device in scale_netbox_devices
    ]
)
# Dedicated records for BGP and IPAM synchronization tests.
for device_name, port, platform in [
    ("fn-bgp-lf-1", 6232, "arista_eos"),
    ("fn-bgp-lf-2", 6233, "arista_eos"),
    ("fn-bgp-lf-3", 6234, "arista_eos"),
    ("fn-bgp-junos-3", 6235, "juniper_junos"),
    ("fn-ipam-sp-1", 6240, "arista_eos"),
    ("fn-ipam-sp-2", 6241, "arista_eos"),
    ("fn-ipam-lf-1", 6242, "arista_eos"),
    ("fn-ipam-lf-2", 6243, "arista_eos"),
    ("fn-ipam-lf-3", 6244, "arista_eos"),
    ("fn-ipam-junos-1", 6245, "juniper_junos"),
    ("fn-ipam-junos-2", 6246, "juniper_junos"),
    ("fn-prefix-sp-1", 6250, "arista_eos"),
    ("fn-prefix-sp-2", 6251, "arista_eos"),
]:
    devices.append(
        {
            "name": device_name,
            "device_type": {
                "slug": slugify("vMX" if platform == "juniper_junos" else "Arista cEOS")
            },
            "device_role": {"name": "VirtualRouter"},
            "tenant": {"name": "NORFAB"},
            "site": {"name": "NORFAB-LAB"},
            "serial": f"FN-{device_name.upper()}",
            "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
            "platform": {"name": platform},
            "local_context_data": {
                "nornir": {
                    "hostname": "127.0.0.1",
                    "port": port,
                    "username": "nornir",
                    "password": "nornir",
                }
            },
        }
    )

# Dedicated records for interface synchronization tests.
for device_name, port in [
    ("fn-if-sp-1", 6200),
    ("fn-if-sp-2", 6201),
    ("fn-if-lf-1", 6202),
    ("fn-if-lf-2", 6203),
    ("fn-if-lf-3", 6204),
]:
    devices.append(
        {
            "name": device_name,
            "device_type": {"slug": slugify("Arista cEOS")},
            "device_role": {"name": "VirtualRouter"},
            "tenant": {"name": "NORFAB"},
            "site": {"name": "NORFAB-LAB"},
            "serial": f"FN-IF-{device_name}",
            "tags": [{"name": "nornir-worker-4"}, {"name": "NORFAB"}],
            "platform": {"name": "arista_eos"},
            "local_context_data": {
                "nornir": {
                    "hostname": "127.0.0.1",
                    "port": port,
                    "username": "nornir",
                    "password": "nornir",
                }
            },
        }
    )

# add fceos3_390-fceos3_399 devices to test multi-threading retrieval
for i in range(10):
    devices.append(
        {
            "name": f"fceos3_39{i}",
            "device_type": {"slug": slugify("Arista cEOS")},
            "device_role": {"name": "VirtualRouter"},
            "tenant": {"name": "SALTNORNIR"},
            "site": {"name": "SALTNORNIR-LAB"},
            "rack": {"name": "R201"},
            "face": "front",
            "platform": {"name": "arista_eos"},
            "tags": [{"name": "nrp3"}],
            "local_context_data": {
                "nornir": {
                    "platform": "arista_eos",
                    "hostname": "10.0.1.10",
                    "port": str(5390 + 1),
                    "password": "nornir",
                    "username": "nornir",
                    "data": {
                        "secrets": [
                            {
                                "bgp": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/BGP/peers_pass"
                            },
                            {
                                "snmp": f"nb://{NB_SECRETS_PLUGIN}/keymaster-1/SNMP/community"
                            },
                        ]
                    },
                }
            },
        }
    )

# append 10 extra devices used by generated 1000-connection payload
devices.extend(
    [
        {
            "name": device_name,
            "device_type": {"slug": slugify("Arista cEOS")},
            "device_role": {"name": "VirtualRouter"},
            "tenant": {"name": "SALTNORNIR"},
            "site": {"name": "SALTNORNIR-LAB"},
            "rack": {"name": "R301"},
            "face": "front",
            "platform": {"name": "arista_eos"},
            "tags": [{"name": "nrp3"}],
        }
        for device_name in bulk_connection_device_names
    ]
)


netbox_secrets_roles = [
    {"name": "SaltNornirCreds"},
    {"name": "SaltSecrets"},
    {"name": "BGP"},
    {"name": "SNMP"},
    {"name": "ISIS"},
    {"name": "OSPF"},
    {"name": "SSH"},
    {"name": "Credentials"},
    {"name": "BGP_PEERS"},
]

netbox_secrets_secrets = [
    {
        "name": "secret1",
        "role": {"name": "SaltSecrets"},
        "device": "fceos4",
        "plaintext": "secret1_value",
    },
    {
        "name": "secret2",
        "role": {"name": "SaltSecrets"},
        "device": "fceos4",
        "plaintext": "secret2_value",
    },
    {
        "name": "secret3",
        "role": {"name": "SaltSecrets"},
        "device": "fceos4",
        "plaintext": "secret3_value",
    },
    {
        "name": "secret4",
        "role": {"name": "SaltSecrets"},
        "device": "fceos4",
        "plaintext": "secret4_value",
    },
    {
        "name": "nrp3_foobar_key_secret",
        "role": {"name": "SaltSecrets"},
        "device": "nrp3",
        "plaintext": "nrp3_foobar_key_value",
    },
    {
        "name": "username",
        "role": {"name": "SaltNornirCreds"},
        "device": "keymaster-1",
        "plaintext": "nornir",
    },
    {
        "name": "password",
        "role": {"name": "SaltNornirCreds"},
        "device": "keymaster-1",
        "plaintext": "nornir",
    },
    {
        "name": "username",
        "role": {"name": "SaltNornirCreds"},
        "device": "fceos4",
        "plaintext": "nornir",
    },
    {
        "name": "password",
        "role": {"name": "SaltNornirCreds"},
        "device": "fceos4",
        "plaintext": "nornir",
    },
    {
        "name": "peers_pass",
        "role": {"name": "BGP"},
        "device": "keymaster-1",
        "plaintext": "123456bgppeer",
    },
    {
        "name": "community",
        "role": {"name": "SNMP"},
        "device": "keymaster-1",
        "plaintext": "qwerty123456",
    },
    {
        "name": "admin_user",
        "role": {"name": "Credentials"},
        "device": "keymaster-1",
        "plaintext": "Nornir123",
    },
    {
        "name": "10.0.1.1",
        "role": {"name": "BGP_PEERS"},
        "device": "keymaster-1",
        "plaintext": "BGPSecret1",
    },
    {
        "name": "10.0.1.2",
        "role": {"name": "BGP_PEERS"},
        "device": "keymaster-1",
        "plaintext": "BGPSecret2",
    },
    {
        "name": "10.0.1.3",
        "role": {"name": "BGP_PEERS"},
        "device": "keymaster-1",
        "plaintext": "BGPSecret3",
    },
    {
        "name": "hello_secret",
        "role": {"name": "OSPF"},
        "device": "keymaster-1",
        "plaintext": "q1w2e3r45t5y",
    },
]

circuit_providers = [{"name": "Provider1"}]
circuit_providers.extend(
    [
        {"name": provider}
        for provider in sorted({c["provider"] for c in scale_netbox_circuits})
    ]
)

circuit_provider_networks = [
    {"name": "Provider1-Net1", "provider": {"name": "Provider1"}}
]
circuit_provider_networks.extend(
    [
        {"name": f"{provider}-network", "provider": {"name": provider}}
        for provider in sorted(
            {
                circuit["provider"]
                for circuit in scale_netbox_circuits
                if not circuit["target_managed"]
            }
        )
    ]
)

provider_accounts = [
    {"provider": {"slug": slugify("Provider1")}, "account": "test_account"}
]

circuit_types = [{"name": "DarkFibre"}]
circuit_types.extend(
    [
        {"name": circuit_type.replace("-", " ").title()}
        for circuit_type in sorted({c["type"] for c in scale_netbox_circuits})
    ]
)

circuits = [
    {
        "provider": {"slug": slugify("Provider1")},
        "type": {"slug": slugify("DarkFibre")},
        "status": "active",
        "cid": "CID1",
        "termination_a": {
            "device": "fceos4",
            "interface": "eth101",
            "termination_type": "dcim.interface",
            "cable": {"type": "smf"},
            "site": "SALTNORNIR-LAB",
        },
        "termination_b": {
            "device": "fceos5",
            "interface": "eth101",
            "termination_type": "dcim.interface",
            "cable": {"type": "smf"},
            "site": "SALTNORNIR-LAB",
        },
        "provider_account": {"account": "test_account"},
    },
    {
        "provider": {"slug": slugify("Provider1")},
        "type": {"slug": slugify("DarkFibre")},
        "status": "active",
        "cid": "CID2",
        "termination_a": {
            "device": "PatchPanel-1",
            "interface": "RearPort6",
            "termination_type": "dcim.rearport",
            "cable": {"type": "smf"},
            "site": "SALTNORNIR-LAB",
        },
        "termination_b": {
            "device": "PatchPanel-3",
            "interface": "RearPort6",
            "termination_type": "dcim.rearport",
            "cable": {"type": "smf"},
            "site": "SALTNORNIR-LAB2",
        },
        "provider_account": {"account": "test_account"},
        "tags": [{"name": "ACCESS"}],
        "description": "some description",
        "comments": "some comments",
        "commit_rate": 10000,
    },
    {
        "provider": {"slug": slugify("Provider1")},
        "type": {"slug": slugify("DarkFibre")},
        "status": "active",
        "cid": "CID3",
        "termination_a": {
            "device": "fceos4",
            "interface": "eth201",
            "termination_type": "dcim.interface",
            "cable": {"type": "smf"},
            "site": "SALTNORNIR-LAB",
        },
        "termination_b": {"provider_network": "Provider1-Net1"},
        "provider_account": {"account": "test_account"},
        "tags": [{"name": "ACCESS"}],
    },
    {
        "provider": {"slug": slugify("Provider1")},
        "type": {"slug": slugify("DarkFibre")},
        "status": "planned",
        "cid": "CID4",
        "termination_a": {
            "device": "fceos4",
            "interface": "eth5",
            "termination_type": "dcim.interface",
            "cable": {"type": "smf"},
            "site": "SALTNORNIR-LAB",
        },
        "termination_b": None,
        "provider_account": {"account": "test_account"},
    },
]
circuits.extend(
    [
        {
            "provider": {"slug": slugify(circuit["provider"])},
            "type": {"slug": slugify(circuit["type"])},
            "status": "active",
            "cid": circuit["cid"],
            "tenant": {"slug": "norfab-scale"},
            "termination_a": {
                "device": circuit["source"],
                "interface": circuit["source_interface"],
                "termination_type": "dcim.interface",
                "cable": {"type": "smf"},
                "site": scale_devices_by_name[circuit["source"]]["site"],
            },
            "termination_b": (
                {
                    "device": circuit["target"],
                    "interface": circuit["target_interface"],
                    "termination_type": "dcim.interface",
                    "cable": {"type": "smf"},
                    "site": scale_devices_by_name[circuit["target"]]["site"],
                }
                if circuit["target_managed"]
                else {"provider_network": f"{circuit['target']}-network"}
            ),
            "description": "NFWeb scale-test topology circuit",
            "tags": [{"name": "norfab-scale"}],
        }
        for circuit in scale_netbox_circuits
    ]
)

config_templates = [
    {
        "name": "NORFAB Design Test Configuration",
        "template_code": "hostname {{ device.name }}",
        "associated_devices": [],
    },
    {
        "name": "Arista cEOS Configuration",
        "template_code": """
{% for server in dns_servers -%}
ip name-server {{ server }}
{% endfor %}        
        """,
        "associated_devices": ["ceos1"],
    },
]


def _netbox_secrets_get_session_key():
    """
    Function to retrieve netbox_secrets session key
    """
    url = NB_URL + "/api/plugins/secrets/get-session-key/"
    token = "Token " + NB_API_TOKEN
    # send request to netbox
    req = requests.post(
        url,
        headers={"authorization": token},
        json={
            "private_key": NB_SECRETS_PRIVATE_KEY.strip(),
            "preserve_key": True,
        },
    )
    if req.status_code == 200:
        log.info("netbox_data obtained netbox-secrets session key")
        return req.json()["session_key"]
    else:
        raise RuntimeError(
            f"netbox_data failed to get netbox_secrets session-key, "
            f"status-code '{req.status_code}', reason '{req.reason}', response "
            f"content '{req.text}'"
        )


def _chunked(items, size=100):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _create_in_batches(endpoint, items, item_name, batch_size=100):
    """Create NetBox objects in batches and fail fast on first error."""
    total_items = len(items)
    total_batches = 0
    for batch in _chunked(items, size=batch_size):
        total_batches += 1
        try:
            endpoint.create(batch)
        except Exception as e:
            log.error(
                f"Creating {item_name} batch failed '{e}', stopping execution",
                exc_info=True,
            )
            raise SystemExit(1)
    log.info(
        f"Created {total_items} {item_name} items in {total_batches} batches (batch-size {batch_size})"
    )


def create_regions():
    log.info("creating regions")
    payloads = [
        dict(region, slug=region.get("slug", slugify(region["name"])))
        for region in regions
    ]
    _create_in_batches(
        endpoint=nb.dcim.regions,
        items=payloads,
        item_name="region",
        batch_size=100,
    )


def ceate_tenants():
    log.info("creating tenants")
    payloads = [
        dict(tenant, slug=tenant.get("slug", slugify(tenant["name"])))
        for tenant in tenants
    ]
    _create_in_batches(
        endpoint=nb.tenancy.tenants,
        items=payloads,
        item_name="tenant",
        batch_size=100,
    )


def create_sites():
    log.info("creating sites")
    payloads = [
        dict(site, slug=site.get("slug", slugify(site["name"]))) for site in sites
    ]
    _create_in_batches(
        endpoint=nb.dcim.sites,
        items=payloads,
        item_name="site",
        batch_size=100,
    )


def create_racks():
    log.info("creating racks")
    payloads = [
        dict(rack, slug=rack.get("slug", slugify(rack["name"]))) for rack in racks
    ]
    _create_in_batches(
        endpoint=nb.dcim.racks,
        items=payloads,
        item_name="rack",
        batch_size=100,
    )


def create_manufacturers():
    log.info("creating manufacturers")
    payloads = [
        dict(manufacturer, slug=manufacturer.get("slug", slugify(manufacturer["name"])))
        for manufacturer in manufacturers
    ]
    _create_in_batches(
        endpoint=nb.dcim.manufacturers,
        items=payloads,
        item_name="manufacturer",
        batch_size=100,
    )


def create_tags():
    log.info("creating tags")
    payloads = [dict(tag, slug=tag.get("slug", slugify(tag["name"]))) for tag in tags]
    _create_in_batches(
        endpoint=nb.extras.tags,
        items=payloads,
        item_name="tag",
        batch_size=100,
    )


def create_platforms():
    log.info("creating platforms")
    payloads = [
        dict(platform, slug=platform.get("slug", slugify(platform["name"])))
        for platform in platforms
    ]
    _create_in_batches(
        endpoint=nb.dcim.platforms,
        items=payloads,
        item_name="platform",
        batch_size=100,
    )


def create_device_types():
    log.info("creating device types")
    for device_type in device_types:
        device_type.setdefault("slug", slugify(device_type["model"]))
        front_ports = device_type.pop("front-ports", [])
        rear_ports = device_type.pop("rear-ports", [])
        try:
            device_type = nb.dcim.device_types.create(**device_type)
            # add rear ports
            for rear_port in rear_ports:
                nb.dcim.rear_port_templates.create(
                    **rear_port, device_type=device_type.id
                )
            # add rear ports
            for front_port in front_ports:
                front_port_rear_ports = front_port.pop("rear_ports")
                rear_port = nb.dcim.rear_port_templates.get(
                    devicetype_id=device_type.id,
                    name=front_port_rear_ports[0]["rear_port"],
                )
                front_port_rear_ports[0]["rear_port"] = rear_port.id
                nb.dcim.front_port_templates.create(
                    **front_port,
                    device_type=device_type.id,
                    rear_ports=front_port_rear_ports,
                )
        except Exception as e:
            log.error(
                f"creating device type '{device_type}' error '{e}'", exc_info=True
            )


def create_device_roles():
    log.info("creating device roles")
    payloads = [
        dict(device_role, slug=device_role.get("slug", slugify(device_role["name"])))
        for device_role in device_roles
    ]
    _create_in_batches(
        endpoint=nb.dcim.device_roles,
        items=payloads,
        item_name="device role",
        batch_size=100,
    )


def create_prefixes():
    log.info("creating prefixes")
    payloads = []
    for prefix in prefixes:
        payload = dict(prefix)
        if payload.get("scope_type") == "dcim.site":
            scope_name = payload.pop("scope_name")
            payload["scope_id"] = nb.dcim.sites.get(name=scope_name).id
        payloads.append(payload)

    _create_in_batches(
        endpoint=nb.ipam.prefixes,
        items=payloads,
        item_name="prefix",
        batch_size=100,
    )


def create_ip_addresses() -> None:
    """Create IP dictionaries, resolving named FHRP group assignments."""
    log.info("creating ip addresses")
    group_names = [
        ip["fhrp_group"]["name"] for ip in ip_addresses if "fhrp_group" in ip
    ]
    group_ids = (
        {group.name: group.id for group in nb.ipam.fhrp_groups.filter(name=group_names)}
        if group_names
        else {}
    )
    payloads = []
    for ip_data in ip_addresses:
        payload = dict(ip_data)
        group = payload.pop("fhrp_group", None)
        if group:
            payload["assigned_object_type"] = "ipam.fhrpgroup"
            payload["assigned_object_id"] = group_ids[group["name"]]
        payloads.append(payload)
    _create_in_batches(
        endpoint=nb.ipam.ip_addresses,
        items=payloads,
        item_name="ip address",
        batch_size=100,
    )


def create_vrfs():
    log.info("creating vrfs")
    _create_in_batches(
        endpoint=nb.ipam.vrfs,
        items=vrfs,
        item_name="vrf",
        batch_size=100,
    )


def create_rir():
    log.info("creating RIRs")
    _create_in_batches(
        endpoint=nb.ipam.rirs,
        items=rirs,
        item_name="RIR",
        batch_size=100,
    )


def create_prefix_roles():
    log.info("creating prefix roles")
    _create_in_batches(
        endpoint=nb.ipam.roles,
        items=prefix_roles,
        item_name="prefix role",
        batch_size=100,
    )


def create_vlans():
    log.info("creating vlans")
    _create_in_batches(
        endpoint=nb.ipam.vlans,
        items=vlans,
        item_name="vlan",
        batch_size=100,
    )


def create_vlan_groups():
    log.info("creating vlan groups")
    payloads = [
        dict(vlan_group, slug=vlan_group.get("slug", slugify(vlan_group["name"])))
        for vlan_group in vlan_groups
    ]
    _create_in_batches(
        endpoint=nb.ipam.vlan_groups,
        items=payloads,
        item_name="vlan group",
        batch_size=100,
    )


def create_interfaces():
    log.info("creating interfaces")
    lag_interfaces = []
    non_lag_parent_interfaces = []
    child_interfaces = []

    # prepare payloads first to allow batched creates
    for interface in interfaces:
        payload = dict(interface)
        if "parent" in payload:
            child_interfaces.append(payload)
            continue
        try:
            if "tagged_vlans" in payload:
                payload["tagged_vlans"] = [
                    nb.ipam.vlans.get(vid=str(vid)).id
                    for vid in payload["tagged_vlans"]
                ]
            if "untagged_vlan" in payload:
                payload["untagged_vlan"] = nb.ipam.vlans.get(
                    vid=str(payload["untagged_vlan"])
                ).id

            if payload.get("type") == "lag":
                lag_interfaces.append(payload)
            else:
                non_lag_parent_interfaces.append(payload)
        except Exception as e:
            log.error(f"creating interface '{interface}' error '{e}'")

    log.info("creating LAG interfaces")
    _create_in_batches(
        endpoint=nb.dcim.interfaces,
        items=lag_interfaces,
        item_name="LAG interface",
        batch_size=100,
    )

    log.info("creating non-LAG parent interfaces")
    _create_in_batches(
        endpoint=nb.dcim.interfaces,
        items=non_lag_parent_interfaces,
        item_name="interface",
        batch_size=100,
    )

    # create child interfaces
    log.info("creating child interfaces")
    child_payloads = []
    for interface in child_interfaces:
        try:
            nb_parent_intf = nb.dcim.interfaces.get(
                name=interface["parent"]["name"], device=interface["device"]["name"]
            )
            interface["parent"] = nb_parent_intf.id
            child_payloads.append(interface)
        except Exception as e:
            log.error(f"creating interface '{interface}' error '{e}'")

    _create_in_batches(
        endpoint=nb.dcim.interfaces,
        items=child_payloads,
        item_name="interface",
        batch_size=100,
    )


def create_mac_addresses():
    if NB_VERSION < 4.2:
        log.info("Skipping MAC addresses population for NetBox versions below 4.2")
        return

    log.info("creating MAC addresses")
    payloads = []
    for mac in mac_addresses:
        interface = nb.dcim.interfaces.get(name=mac["interface"], device=mac["device"])
        if interface is None:
            raise RuntimeError(
                f"Interface '{mac['device']}:{mac['interface']}' not found for MAC '{mac['mac_address']}'"
            )
        payloads.append(
            {
                "mac_address": mac["mac_address"],
                "assigned_object_type": "dcim.interface",
                "assigned_object_id": interface.id,
            }
        )

    _create_in_batches(
        endpoint=nb.dcim.mac_addresses,
        items=payloads,
        item_name="mac address",
        batch_size=100,
    )


def create_console_server_ports():
    log.info("creating console server ports")
    _create_in_batches(
        endpoint=nb.dcim.console_server_ports,
        items=console_server_ports,
        item_name="console server port",
        batch_size=100,
    )


def create_console_ports():
    log.info("creating console ports")
    _create_in_batches(
        endpoint=nb.dcim.console_ports,
        items=console_ports,
        item_name="console port",
        batch_size=100,
    )


def create_devices():
    log.info("creating devices")
    payloads = []
    for device in devices:
        payload = dict(device)
        payload.setdefault("slug", slugify(payload["name"]))
        #  'device_role' field on the Device model has been renamed to 'role' starting Netbox 3.6
        if NB_VERSION >= 3.6:
            payload["role"] = payload.pop("device_role")
        payloads.append(payload)

    _create_in_batches(
        endpoint=nb.dcim.devices,
        items=payloads,
        item_name="device",
        batch_size=100,
    )


def create_vrrp() -> None:
    """Create FHRP groups and interface assignments from the VRRP dictionaries."""
    log.info("creating VRRP groups and assignments")
    if not vrrp_groups:
        return
    _create_in_batches(
        endpoint=nb.ipam.fhrp_groups,
        items=[
            {key: value for key, value in group.items() if key != "assignments"}
            for group in vrrp_groups
        ],
        item_name="VRRP group",
    )
    group_ids = {
        group.name: group.id
        for group in nb.ipam.fhrp_groups.filter(
            name=[group["name"] for group in vrrp_groups]
        )
    }
    assignments = [
        assignment for group in vrrp_groups for assignment in group["assignments"]
    ]
    if not assignments:
        return
    interface_ids = {
        (interface.device.name, interface.name): interface.id
        for interface in nb.dcim.interfaces.filter(
            device=sorted({assignment["device"] for assignment in assignments}),
            name=sorted({assignment["interface"] for assignment in assignments}),
        )
    }
    _create_in_batches(
        endpoint=nb.ipam.fhrp_group_assignments,
        items=[
            {
                "group": group_ids[group["name"]],
                "interface_type": "dcim.interface",
                "interface_id": interface_ids[
                    (assignment["device"], assignment["interface"])
                ],
                "priority": assignment["priority"],
            }
            for group in vrrp_groups
            for assignment in group["assignments"]
        ],
        item_name="VRRP assignment",
    )


def associate_ip_adress_to_devices():
    """Function to associate IP adresses to device intefaces and to associate vrfs to interfaces and ip adresses"""
    log.info("associating primary ip adresses to devices")
    for i in ip_adress_to_devices:
        device = nb.dcim.devices.get(name=i["device"])
        interface = nb.dcim.interfaces.get(name=i["interface"], device=i["device"])
        ip = nb.ipam.ip_addresses.get(address=i["address"])
        ip.assigned_object_id = interface.id
        ip.assigned_object_type = "dcim.interface"
        if i.get("vrf"):
            vrf = nb.ipam.vrfs.get(name=i["vrf"]["name"])
            ip.vrf = vrf.id
            interface.vrf = vrf.id
            interface.save()
        ip.save()
        if i.get("primary_device_ip"):
            device.primary_ip4 = ip.id
            device.save()


# {
#     "type": "cat6a",
#     "a_terminations": [{"device": "fceos4", "interface": f"eth{i}", "termination_type": "dcim.interface"}],
#     "b_terminations": [{"device": "fceos5", "interface": f"eth{i}", "termination_type": "dcim.interface"}],
#     "status": "active",
#     "tenant": {"slug": "saltnornir"},
# }
def create_connections():
    log.info("creatig connections")
    endpoint_by_termination_type = {
        "dcim.interface": nb.dcim.interfaces,
        "dcim.consoleport": nb.dcim.console_ports,
        "dcim.consoleserverport": nb.dcim.console_server_ports,
        "dcim.frontport": nb.dcim.front_ports,
        "dcim.rearport": nb.dcim.rear_ports,
        "dcim.powerport": nb.dcim.power_ports,
        "dcim.poweroutlet": nb.dcim.power_outlets,
    }
    termination_id_cache = {
        termination_type: {} for termination_type in endpoint_by_termination_type
    }

    def _get_termination_id(termination_type, device, interface_name):
        endpoint = endpoint_by_termination_type.get(termination_type)
        if endpoint is None:
            raise ValueError(f"Unsupported a_termination_type '{termination_type}'")

        per_type_cache = termination_id_cache[termination_type]
        if device not in per_type_cache:
            per_type_cache[device] = {
                record.name: record.id for record in endpoint.filter(device=device)
            }

        term_id = per_type_cache[device].get(interface_name)
        if term_id is None:
            raise LookupError(
                f"Termination not found for type '{termination_type}', device '{device}', interface '{interface_name}'"
            )
        return term_id

    cable_payloads = []
    for connection in connections:
        payload = dict(connection)

        a_termination_type = payload["a_terminations"][0]["termination_type"]
        b_termination_type = payload["b_terminations"][0]["termination_type"]
        if a_termination_type not in endpoint_by_termination_type:
            raise ValueError(f"Unsupported a_termination_type '{a_termination_type}'")
        if b_termination_type not in endpoint_by_termination_type:
            raise ValueError(f"Unsupported a_termination_type '{b_termination_type}'")

        payload["a_terminations"] = [
            {
                "object_type": a_termination_type,
                "object_id": _get_termination_id(
                    a_termination_type,
                    tp["device"],
                    tp["interface"],
                ),
            }
            for tp in payload["a_terminations"]
        ]
        payload["b_terminations"] = [
            {
                "object_type": b_termination_type,
                "object_id": _get_termination_id(
                    b_termination_type,
                    tp["device"],
                    tp["interface"],
                ),
            }
            for tp in payload["b_terminations"]
        ]
        cable_payloads.append(payload)

    _create_in_batches(
        endpoint=nb.dcim.cables,
        items=cable_payloads,
        item_name="connection",
        batch_size=100,
    )


def create_netbox_secrets_roles():
    log.info("creating netbox_secrets secret roles")
    session_key = _netbox_secrets_get_session_key()
    url = NB_URL + "/api/plugins/secrets/secret-roles/"
    token = "Token " + NB_API_TOKEN
    for role in netbox_secrets_roles:
        role.setdefault("slug", slugify(role["name"]))
        # send request to netbox
        req = requests.post(
            url,
            headers={"X-Session-Key": session_key, "authorization": token},
            json=role,
        )
        if req.status_code != 201:
            log.error(
                f"netbox_data failed to create netbox_secrets secret role '{role}', "
                f"status-code '{req.status_code}', reason '{req.reason}', response "
                f"content '{req.text}'"
            )


def create_netbox_secrets_secrets():
    log.info("creating netbox_secrets secrets")
    session_key = _netbox_secrets_get_session_key()
    url = NB_URL + "/api/plugins/secrets/secrets/"
    token = "Token " + NB_API_TOKEN
    for secret in netbox_secrets_secrets:
        device = nb.dcim.devices.get(name=secret.pop("device"))
        secret["assigned_object_id"] = device.id
        secret["assigned_object_type"] = "dcim.device"
        # send request to netbox
        req = requests.post(
            url,
            headers={"X-Session-Key": session_key, "authorization": token},
            json=secret,
        )
        if req.status_code != 201:
            log.error(
                f"netbox_data failed to create netbox_secrets secret '{secret}', "
                f"status-code '{req.status_code}', reason '{req.reason}', response "
                f"content '{req.text}'"
            )


def create_inventory_items_roles():
    log.info("creating inventory items roles")
    for role in inventory_items_roles:
        try:
            nb.dcim.inventory_item_roles.create(**role)
        except Exception as e:
            log.error(f"creating inventory item role '{role}' error '{e}'")


def create_inventory_items():
    log.info("creating inventory items")
    for item in inventory_items:
        component = item.pop("component")
        interface = nb.dcim.interfaces.get(
            device=item["device"]["name"],
            name=component["name"],
        )
        try:
            nb.dcim.inventory_items.create(**item, component_id=interface.id)
        except Exception as e:
            log.error(f"creating inventory item '{item}' error '{e}'")


def create_circuit_providers():
    log.info("creating curcuit providerss")
    for item in circuit_providers:
        try:
            nb.circuits.providers.create(**item, slug=slugify(item["name"]))
        except Exception as e:
            log.error(f"creating circuit provider '{item}' error '{e}'")


def create_circuit_types():
    log.info("creating curcuit types")
    for item in circuit_types:
        try:
            nb.circuits.circuit_types.create(**item, slug=slugify(item["name"]))
        except Exception as e:
            log.error(f"creating circuit type '{item}' error '{e}'")


def create_circuits():
    log.info("creating curcuits")
    for item in circuits:
        try:
            termination_a = item.pop("termination_a")
            termination_b = item.pop("termination_b")
            # provider account supported starting with netbox 3.5 only
            if NB_VERSION < 3.5:
                _ = circuit.pop("provider_account")
            circuit = nb.circuits.circuits.create(**item)
            # add terminations
            if NB_VERSION >= 4.2:
                # add termination A
                if termination_a and "provider_network" in termination_a:
                    nb_provider_network_a = nb.circuits.provider_networks.get(
                        name=termination_a["provider_network"]
                    )
                    cterm_a = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="A",
                        termination_type="circuits.providernetwork",
                        termination_id=nb_provider_network_a.id,
                    )
                elif termination_a:
                    nb_site_a = nb.dcim.sites.get(slug=slugify(termination_a["site"]))
                    cterm_a = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="A",
                        termination_type="dcim.site",
                        termination_id=nb_site_a.id,
                    )
                # add termination B
                if termination_b and "provider_network" in termination_b:
                    nb_provider_network_b = nb.circuits.provider_networks.get(
                        name=termination_b["provider_network"]
                    )
                    cterm_z = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="Z",
                        termination_type="circuits.providernetwork",
                        termination_id=nb_provider_network_b.id,
                    )
                elif termination_b:
                    nb_site_b = nb.dcim.sites.get(slug=slugify(termination_b["site"]))
                    cterm_z = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="Z",
                        termination_type="dcim.site",
                        termination_id=nb_site_b.id,
                    )
            else:
                # add termination A
                if termination_a and "provider_network" in termination_a:
                    cterm_a = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="A",
                        provider_network={"name": termination_a["provider_network"]},
                    )
                elif termination_a:
                    cterm_a = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="A",
                        site={"slug": slugify(termination_a["site"])},
                    )
                # add termination B
                if termination_b and "provider_network" in termination_b:
                    cterm_z = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="Z",
                        provider_network={"name": termination_b["provider_network"]},
                    )
                elif termination_b:
                    cterm_z = nb.circuits.circuit_terminations.create(
                        circuit=circuit.id,
                        term_side="Z",
                        site={"slug": slugify(termination_b["site"])},
                    )
            # add cable A
            if termination_a and "provider_network" not in termination_a:
                cable_a = termination_a.pop("cable", None)
                if termination_a["termination_type"] == "dcim.interface":
                    intf_a = nb.dcim.interfaces.get(
                        device=termination_a["device"], name=termination_a["interface"]
                    )
                elif termination_a["termination_type"] == "dcim.rearport":
                    intf_a = nb.dcim.rear_ports.get(
                        device=termination_a["device"], name=termination_a["interface"]
                    )
                nb.dcim.cables.create(
                    **cable_a,
                    a_terminations=[
                        {
                            "object_type": termination_a["termination_type"],
                            "object_id": intf_a.id,
                        }
                    ],
                    b_terminations=[
                        {
                            "object_type": "circuits.circuittermination",
                            "object_id": cterm_a.id,
                        }
                    ],
                )
            # add cable B
            if termination_b and "provider_network" not in termination_b:
                cable_b = termination_b.pop("cable", None)
                if termination_b["termination_type"] == "dcim.interface":
                    intf_b = nb.dcim.interfaces.get(
                        device=termination_b["device"], name=termination_b["interface"]
                    )
                elif termination_b["termination_type"] == "dcim.rearport":
                    intf_b = nb.dcim.rear_ports.get(
                        device=termination_b["device"], name=termination_b["interface"]
                    )
                nb.dcim.cables.create(
                    **cable_b,
                    a_terminations=[
                        {
                            "object_type": termination_b["termination_type"],
                            "object_id": intf_b.id,
                        }
                    ],
                    b_terminations=[
                        {
                            "object_type": "circuits.circuittermination",
                            "object_id": cterm_z.id,
                        }
                    ],
                )
        except Exception as e:
            log.exception(f"creating circuit '{item}' error '{e}'")


def create_power_outlet_ports():
    log.info("creating power outlet ports")
    _create_in_batches(
        endpoint=nb.dcim.power_outlets,
        items=power_outlet_ports,
        item_name="power outlet port",
        batch_size=100,
    )


def create_power_ports():
    log.info("creating power ports")
    _create_in_batches(
        endpoint=nb.dcim.power_ports,
        items=power_ports,
        item_name="power port",
        batch_size=100,
    )


def create_circuit_provider_accounts():
    log.info("creating provider accounts")
    for item in provider_accounts:
        try:
            nb.circuits.provider_accounts.create(**item)
        except Exception as e:
            log.error(f"creating provider account '{item}' error '{e}'")


def create_config_templates():
    log.info("creating config templates")
    for item in config_templates:
        associated_devices = item.pop("associated_devices")
        try:
            nb.extras.config_templates.create(**item)
        except Exception as e:
            log.error(f"creating config template '{item['name']}' error '{e}'")
        for device in associated_devices:
            try:
                nb_device = nb.dcim.devices.get(name=device)
                print(nb_device.config_template)
            except Exception as e:
                log.error(
                    f"creating config template '{item['name']}' error associating with device {'device'} '{e}'"
                )


def create_custom_fields():
    log.info("creating custom fields")
    payloads = []
    for custom_field in custom_fields:
        payload = dict(custom_field)
        if NB_VERSION < 4.0:
            payload["content_types"] = payload.pop("object_types")
            payload["object_type"] = payload.pop("related_object_type")
        payloads.append(payload)

    _create_in_batches(
        endpoint=nb.extras.custom_fields,
        items=payloads,
        item_name="custom field",
        batch_size=100,
    )


def creat_circuit_provider_networks():
    log.info("creating circuit provider networks")
    for item in circuit_provider_networks:
        try:
            nb.circuits.provider_networks.create(**item)
        except Exception as e:
            log.error(f"creating provider network '{item}' error '{e}'")


def create_bgp_peer_groups():
    """Create BGP peer groups using netbox_bgp plugin API"""
    log.info("creating BGP peer groups")
    for peer_group in bgp_peer_groups:
        try:
            # Create BGP peer group using the plugin API
            nb.plugins.bgp.peer_group.create(**peer_group)
        except Exception as e:
            log.error(f"creating BGP peer group '{peer_group['name']}' error '{e}'")
            log.error(traceback.format_exc())


DESIGN_ASN_CHOICE_NUMBER = 4200999670
DESIGN_ASN_CHOICE_FIELD = "norfab_design_asn_source"
DESIGN_ASN_NOTE_FIELD = "norfab_design_asn_note"
DESIGN_ASN_CHOICE_SET = "NORFAB DESIGN ASN SOURCE CHOICES"
DESIGN_ASN_CHOICE_RIR = "NORFAB DESIGN ASN CHOICE RIR"
DESIGN_ASN_CHOICE_VALUES = ["ABC", "XYZ"]


def seed_design_asn_choice_data(
    api: pynetbox.core.api.Api,
) -> pynetbox.core.response.Record:
    """Seed the dedicated ASN and multi-select field used by the design test."""
    choice_set = api.extras.custom_field_choice_sets.get(
        name=DESIGN_ASN_CHOICE_SET
    ) or api.extras.custom_field_choice_sets.create(
        name=DESIGN_ASN_CHOICE_SET,
        extra_choices=[[value, value] for value in DESIGN_ASN_CHOICE_VALUES],
    )
    if not api.extras.custom_fields.get(name=DESIGN_ASN_CHOICE_FIELD):
        api.extras.custom_fields.create(
            name=DESIGN_ASN_CHOICE_FIELD,
            type="multiselect",
            object_types=["ipam.asn"],
            choice_set=choice_set.id,
        )
    if not api.extras.custom_fields.get(name=DESIGN_ASN_NOTE_FIELD):
        api.extras.custom_fields.create(
            name=DESIGN_ASN_NOTE_FIELD, type="text", object_types=["ipam.asn"]
        )
    rir = api.ipam.rirs.get(name=DESIGN_ASN_CHOICE_RIR) or api.ipam.rirs.create(
        name=DESIGN_ASN_CHOICE_RIR, slug="norfab-design-asn-choice-rir", is_private=True
    )
    asn = api.ipam.asns.get(asn=DESIGN_ASN_CHOICE_NUMBER)
    if asn:
        if asn.rir.id != rir.id:
            raise ValueError(f"ASN {DESIGN_ASN_CHOICE_NUMBER} is already in use")
        return asn
    return api.ipam.asns.create(
        asn=DESIGN_ASN_CHOICE_NUMBER,
        rir=rir.id,
        description="NORFAB DESIGN ASN CHOICE SEED",
        custom_fields={DESIGN_ASN_CHOICE_FIELD: DESIGN_ASN_CHOICE_VALUES},
    )


def create_bgp_asn():
    """Create BGP ASNs (Autonomous System Numbers) using netbox_bgp plugin API"""
    log.info("creating BGP ASNs")
    for asn_data in bgp_asns:
        try:
            # Get RIR if specified
            asn_create_data = {
                "asn": asn_data["asn"],
                "description": asn_data.get("description", ""),
            }

            if asn_data.get("rir"):
                rir = nb.ipam.rirs.get(slug=asn_data["rir"])
                if rir:
                    asn_create_data["rir"] = rir.id
                else:
                    log.warning(
                        f"RIR '{asn_data['rir']}' not found for ASN {asn_data['asn']}"
                    )

            nb.ipam.asns.create(**asn_create_data)
        except Exception as e:
            log.error(f"creating BGP ASN '{asn_data['asn']}' error '{e}'")
            log.error(traceback.format_exc())


def create_bgp_peerings():
    """Create BGP peerings using netbox_bgp plugin API"""
    log.info("creating BGP peerings")
    for peering in bgp_peerings:
        try:
            # Get device IPs
            ip_a = nb.ipam.ip_addresses.get(address=peering["ip_a"])
            ip_b = nb.ipam.ip_addresses.get(address=peering["ip_b"])

            if not ip_a or not ip_b:
                log.error(
                    f"BGP peering '{peering['name']}': IP addresses not found - {peering}"
                )
                continue

            # Prepare BGP session data
            bgp_session_data = {
                "name": peering["name"],
                "description": peering.get("description", ""),
                "status": peering.get("status", "active"),
                "local_address": ip_a.id,
                "remote_address": ip_b.id,
            }

            # Add device if specified
            if peering.get("device"):
                device = nb.dcim.devices.get(name=peering["device"])
                if device:
                    bgp_session_data["device"] = device.id
                else:
                    log.warning(
                        f"Device '{peering['device']}' not found for peering '{peering['name']}'"
                    )

            # Add tenant if specified
            if peering.get("tenant"):
                tenant = nb.tenancy.tenants.get(name=peering["tenant"])
                if tenant:
                    bgp_session_data["tenant"] = tenant.id
                else:
                    log.warning(
                        f"Tenant '{peering['tenant']}' not found for peering '{peering['name']}'"
                    )

            # Add site if specified
            if peering.get("site"):
                site = nb.dcim.sites.get(name=peering["site"])
                if site:
                    bgp_session_data["site"] = site.id
                else:
                    log.warning(
                        f"Site '{peering['site']}' not found for peering '{peering['name']}'"
                    )

            # Add local AS if specified
            if peering.get("local_as"):
                local_asn = nb.ipam.asns.get(asn=peering["local_as"])
                if local_asn:
                    bgp_session_data["local_as"] = local_asn.id
                else:
                    log.warning(
                        f"Local ASN '{peering['local_as']}' not found for peering '{peering['name']}'"
                    )

            # Add remote AS if specified
            if peering.get("remote_as"):
                remote_asn = nb.ipam.asns.get(asn=peering["remote_as"])
                if remote_asn:
                    bgp_session_data["remote_as"] = remote_asn.id
                else:
                    log.warning(
                        f"Remote ASN '{peering['remote_as']}' not found for peering '{peering['name']}'"
                    )

            # Add peer group if specified
            if peering.get("peer_group"):
                peer_group = nb.plugins.bgp.peer_group.get(name=peering["peer_group"])
                if peer_group:
                    bgp_session_data["peer_group"] = peer_group.id
                else:
                    log.warning(
                        f"BGP peer group '{peering['peer_group']}' not found for peering '{peering['name']}'"
                    )
                    continue

            # Create BGP session using the plugin API
            # The netbox_bgp plugin adds endpoints under plugins.bgp
            nb.plugins.bgp.session.create(**bgp_session_data)
        except Exception as e:
            log.error(f"creating BGP peering '{peering['name']}' error '{e}'")
            log.error(traceback.format_exc())


# -----------------------------------------------------------------------------------
# DELETE functions
# -----------------------------------------------------------------------------------


def delete_netbox_secrets_secrets():
    log.info("deleting netbox_secrets secrets")
    session_key = _netbox_secrets_get_session_key()
    url = NB_URL + "api/plugins/secrets/secrets/"
    token = "Token " + NB_API_TOKEN
    req = requests.get(
        url, headers={"X-Session-Key": session_key, "authorization": token}, json={}
    )
    if req.status_code != 200:
        raise SystemExit(
            f"netbox_data failed to retrieve netbox_secrets secrets from '{url}', toke '{token}', "
            f"status-code '{req.status_code}', reason '{req.reason}', response "
            f"content '{req.text}'"
        )
    # delete secrets one by one
    for secret in req.json()["results"]:
        req = requests.delete(
            url + f"/{secret['id']}",
            headers={"X-Session-Key": session_key, "authorization": token},
            json={},
        )
        if req.status_code != 204:
            log.error(
                f"netbox_data failed to delete netbox_secrets secret '{secret}', "
                f"status-code '{req.status_code}', reason '{req.reason}', response "
                f"content '{req.text}'"
            )


def delete_netbox_secrets_roles():
    log.info("deleting netbox_secrets secret roles")
    session_key = _netbox_secrets_get_session_key()
    url = NB_URL + "/api/plugins/secrets/secret-roles/"
    token = "Token " + NB_API_TOKEN
    # get existing roles
    req = requests.get(
        url, headers={"X-Session-Key": session_key, "authorization": token}, json={}
    )
    if req.status_code != 200:
        log.error(
            f"netbox_data failed to get netbox_secrets secret roles, "
            f"status-code '{req.status_code}', reason '{req.reason}', response "
            f"content '{req.text}'"
        )
    # delete roles
    req = requests.delete(
        url,
        headers={"X-Session-Key": session_key, "authorization": token},
        json=[{"id": i["id"]} for i in req.json()["results"]],
    )
    if req.status_code != 204:
        log.error(
            f"netbox_data failed to delete netbox_secrets secret roles, "
            f"status-code '{req.status_code}', reason '{req.reason}', response "
            f"content '{req.text}'"
        )


def delete_devices():
    log.info("deleting devices")
    for device in devices:
        try:
            nb_device = nb.dcim.devices.get(name=device["name"])
            if nb_device:
                nb_device.delete()
        except Exception as e:
            log.error(f"deleting device '{device}' error '{e}'")


def delete_prefixes():
    log.info("deleting prefixes")
    for prefix in prefixes:
        try:
            pfx = nb.ipam.prefixes.filter(prefix=prefix["prefix"])
            for p in pfx:
                p.delete()
        except Exception as e:
            log.error(f"deleting ip address '{prefix}' error '{e}'")


def delete_prefix_roles():
    log.info("deleting prefix roles")
    for role in prefix_roles:
        try:
            roles = nb.ipam.roles.filter(name=role["name"])
            for r in roles:
                r.delete()
        except Exception as e:
            log.error(f"deleting prefix roles '{role}' error '{e}'")


def delete_ip_addresses():
    log.info("deleting ip addresses")
    for ip_address in ip_addresses:
        try:
            ips = nb.ipam.ip_addresses.filter(address=ip_address["address"])
            for ip in ips:
                ip.delete()
        except Exception as e:
            log.error(f"deleting ip address '{ip_address}' error '{e}'")


def delete_vrfs():
    log.info("deleting vrfs")
    for vrf in vrfs:
        try:
            vrf_nb = nb.ipam.vrfs.filter(name=vrf["name"])
            if vrf_nb:
                for v in vrf_nb:
                    v.delete()
        except Exception as e:
            log.error(f"deleting vrf '{vrf}' error '{e}'")


def delete_vlans():
    log.info("deleting all vlans")
    try:
        nb_vlans = nb.ipam.vlans.all()
        for vlan in nb_vlans:
            vlan.delete()
    except Exception as e:
        log.error(f"deleting all vlans error '{e}'")


def delete_vlan_groups():
    log.info("deleting vlan groups")
    for vlan_group in vlan_groups:
        try:
            nb_vlan_group = nb.ipam.vlan_groups.get(name=vlan_group["name"])
            if nb_vlan_group:
                nb_vlan_group.delete()
        except Exception as e:
            log.error(f"deleting vlan group '{vlan_group}' error '{e}'")


def delete_device_roles():
    log.info("delete device roles")
    for device_role in device_roles:
        try:
            nb_device_role = nb.dcim.device_roles.get(name=device_role["name"])
            if nb_device_role:
                nb_device_role.delete()
        except Exception as e:
            log.error(f"deleting device role '{device_role}' error '{e}'")


def delete_device_types():
    log.info("deleting device types")
    for device_type in device_types:
        try:
            nb_device_type = nb.dcim.device_types.get(
                model=device_type["model"],
                manufacturer=slugify(device_type["manufacturer"]["name"]),
            )
            if nb_device_type:
                nb_device_type.delete()
        except Exception as e:
            log.error(f"deleting device type '{device_type}' error '{e}'")


def delete_platforms():
    log.info("deleting platforms")
    for platform in platforms:
        try:
            nb_platform = nb.dcim.platforms.get(name=platform["name"])
            if nb_platform:
                nb_platform.delete()
        except Exception as e:
            log.error(f"deleting platform '{platform}' error '{e}'")


def delete_manufacturers():
    log.info("deleting manufacturers")
    for manufacturer in manufacturers:
        try:
            nb_manufacturer = nb.dcim.manufacturers.get(name=manufacturer["name"])
            if nb_manufacturer:
                nb_manufacturer.delete()
        except Exception as e:
            log.error(f"deleting manufacturer '{manufacturer}' error '{e}'")


def delete_tags():
    log.info("deleting tags")
    for tag in tags:
        try:
            nb_tag = nb.extras.tags.get(name=tag["name"])
            if nb_tag:
                nb_tag.delete()
        except Exception as e:
            log.error(f"deleting tag '{tag}' error '{e}'")


def delete_rir():
    log.info("deleting RIRs")
    for rir in rirs:
        try:
            nb_rir = nb.ipam.rirs.get(slug=rir["slug"])
            if nb_rir:
                nb_rir.delete()
        except Exception as e:
            log.error(f"deleting RIR '{rir}' error '{e}'")


def delete_racks():
    log.info("deleting racks")
    for rack in racks:
        try:
            nb_rack = nb.dcim.racks.filter(name=rack["name"])
            if nb_rack:
                for i in nb_rack:
                    i.delete()
        except Exception as e:
            log.error(f"deleting racks '{rack}' error '{e}'")


def delete_regions():
    log.info("deleting regions")
    for region in regions:
        try:
            nb_region = nb.dcim.regions.get(name=region["name"])
            if nb_region:
                nb_region.delete()
        except Exception as e:
            log.error(f"deleting region '{region}' error '{e}'")


def delete_tenants():
    log.info("deleting tenants")
    for tenant in tenants:
        try:
            nb_tenant = nb.tenancy.tenants.get(name=tenant["name"])
            if nb_tenant:
                nb_tenant.delete()
        except Exception as e:
            log.error(f"deleting tenant '{tenant}' error '{e}'")


def delete_connections():
    log.info("deleting all connections")
    try:
        nb_connections = nb.dcim.cables.all()
        for i in nb_connections:
            i.delete()
    except Exception as e:
        log.error(f"deleting all connections error '{e}'")


def delete_sites():
    log.info("deleting sites")
    for site in sites:
        try:
            nb_site = nb.dcim.sites.get(name=site["name"])
            if nb_site:
                nb_site.delete()
        except Exception as e:
            log.error(f"deleting site '{site}' error '{e}'")


def delete_inventory_items_roles():
    log.info("deleting inventory items roles")
    for role in inventory_items_roles:
        try:
            nb_role = nb.dcim.inventory_item_roles.get(name=role["name"])
            if nb_role:
                nb_role.delete()
        except Exception as e:
            log.error(f"deleting inventory item role '{role}' error '{e}'")


def delete_circuits():
    log.info("deleting all circuits")
    try:
        nb_circuits = nb.circuits.circuits.all()
        for i in nb_circuits:
            i.delete()
    except Exception as e:
        log.error(f"deleting all circuits error '{e}'")


def delete_circuit_providers():
    log.info("deleting all circuits providers")
    try:
        nb_circuits_providers = nb.circuits.providers.all()
        for i in nb_circuits_providers:
            i.delete()
    except Exception as e:
        log.error(f"deleting all providers error '{e}'")


def delete_circuit_types():
    log.info("deleting all circuits types")
    try:
        nb_circuits_types = nb.circuits.circuit_types.all()
        for i in nb_circuits_types:
            i.delete()
    except Exception as e:
        log.error(f"deleting all providers error '{e}'")


def delete_config_templates():
    log.info("deleting all config templates")
    try:
        templates = nb.extras.config_templates.all()
        for i in templates:
            i.delete()
    except Exception as e:
        log.error(f"deleting all config templates error '{e}'")


def delete_circuit_provider_accounts():
    log.info("deleting all circuit provider accounts")
    try:
        accounts = nb.circuits.provider_accounts.all()
        for i in accounts:
            i.delete()
    except Exception as e:
        log.error(f"deleting all circuit provider accounts error '{e}'")


def delete_circuit_provider_networks():
    log.info("deleting all circuit provider networks")
    try:
        networks = nb.circuits.provider_networks.all()
        for i in networks:
            i.delete()
    except Exception as e:
        log.error(f"deleting all circuit provider networks error '{e}'")


def delete_bgp_peerings():
    """Delete all BGP peerings using netbox_bgp plugin API"""
    log.info("deleting all BGP peerings")
    try:
        # Get all BGP sessions from the plugin
        bgp_sessions = nb.plugins.bgp.session.all()
        for session in bgp_sessions:
            session.delete()
    except Exception as e:
        log.error(f"deleting BGP peerings error '{e}'")
        log.error(traceback.format_exc())


def delete_bgp_peer_groups():
    """Delete all BGP peer groups using netbox_bgp plugin API"""
    log.info("deleting all BGP peer groups")
    try:
        # Get all BGP peer groups from the plugin
        peer_groups = nb.plugins.bgp.peer_group.all()
        for peer_group in peer_groups:
            peer_group.delete()
    except Exception as e:
        log.error(f"deleting BGP peer groups error '{e}'")
        log.error(traceback.format_exc())


def delete_bgp_asn():
    """Delete all BGP ASNs using netbox_bgp plugin API"""
    log.info("deleting all BGP ASNs")
    try:
        # Get all BGP ASNs from the plugin
        asns = nb.ipam.asns.all()
        for asn in asns:
            asn.delete()
    except Exception as e:
        log.error(f"deleting BGP ASNs error '{e}'")
        log.error(traceback.format_exc())


def delete_custom_fields():
    log.info("deleting custom fields")
    for custom_field in custom_fields:
        try:
            nb_custom_field = nb.extras.custom_fields.get(name=custom_field["name"])
            if nb_custom_field:
                nb_custom_field.delete()
        except Exception as e:
            log.error(f"deleting custom field '{custom_field['name']}' error '{e}'")


def clean_up_netbox():
    # delete_netbox_secrets_secrets()
    # delete_netbox_secrets_roles()
    delete_bgp_peerings()
    delete_custom_fields()
    delete_bgp_peer_groups()
    delete_bgp_asn()
    for endpoint, name in (
        (nb.extras.custom_fields, DESIGN_ASN_CHOICE_FIELD),
        (nb.extras.custom_fields, DESIGN_ASN_NOTE_FIELD),
        (nb.extras.custom_field_choice_sets, DESIGN_ASN_CHOICE_SET),
        (nb.ipam.rirs, DESIGN_ASN_CHOICE_RIR),
    ):
        record = endpoint.get(name=name)
        if record:
            record.delete()
    delete_rir()
    delete_connections()
    delete_circuits()
    delete_circuit_provider_accounts()
    delete_circuit_provider_networks()
    delete_circuit_providers()
    delete_circuit_types()
    delete_devices()
    delete_prefixes()
    delete_prefix_roles()
    delete_ip_addresses()
    delete_vrrp()
    delete_vrfs()
    delete_vlans()
    delete_vlan_groups()
    delete_device_roles()
    delete_device_types()
    delete_platforms()
    delete_manufacturers()
    delete_tags()
    delete_racks()
    delete_sites()
    delete_regions()
    delete_tenants()
    delete_inventory_items_roles()
    delete_config_templates()


def populate_netbox():
    create_regions()
    ceate_tenants()
    create_sites()
    create_racks()
    create_manufacturers()
    create_device_types()
    create_device_roles()
    create_platforms()
    create_vrfs()
    create_custom_fields()
    create_rir()
    create_prefix_roles()
    create_prefixes()
    create_tags()
    create_devices()
    create_vlan_groups()
    create_vlans()
    create_interfaces()
    create_vrrp()
    create_ip_addresses()
    create_mac_addresses()
    create_power_outlet_ports()
    create_power_ports()
    create_inventory_items_roles()
    create_inventory_items()
    create_console_server_ports()
    create_console_ports()
    associate_ip_adress_to_devices()
    create_connections()
    # create_netbox_secrets_roles()
    # create_netbox_secrets_secrets()
    create_circuit_providers()
    creat_circuit_provider_networks()
    create_circuit_provider_accounts()
    create_circuit_types()
    create_circuits()
    create_config_templates()
    create_bgp_asn()
    seed_design_asn_choice_data(nb)
    create_bgp_peer_groups()
    create_bgp_peerings()


def delete_interfaces():
    """Remove all interfaces so the interface seed data can be recreated."""
    log.info("deleting all interfaces")
    for interface in nb.dcim.interfaces.all():
        interface.delete()


def delete_vrrp() -> None:
    """Delete only dictionary-defined FHRP groups and their assignments."""
    log.info("deleting VRRP groups and assignments")
    if not vrrp_groups:
        return
    groups = list(
        nb.ipam.fhrp_groups.filter(name=[group["name"] for group in vrrp_groups])
    )
    if groups:
        nb.ipam.fhrp_groups.delete(groups)


def delete_mac_addresses():
    """Remove all MAC addresses so the MAC address seed data can be recreated."""
    if NB_VERSION < 4.2:
        log.info("Skipping MAC addresses cleanup for NetBox versions below 4.2")
        return

    log.info("deleting all MAC addresses")
    for mac_address in nb.dcim.mac_addresses.all():
        mac_address.delete()


def delete_power_outlet_ports():
    """Remove all power outlet ports so their seed data can be recreated."""
    log.info("deleting all power outlet ports")
    for port in nb.dcim.power_outlets.all():
        port.delete()


def delete_power_ports():
    """Remove all power ports so their seed data can be recreated."""
    log.info("deleting all power ports")
    for port in nb.dcim.power_ports.all():
        port.delete()


def delete_inventory_items():
    """Remove all inventory items so the inventory item seed data can be recreated."""
    log.info("deleting all inventory items")
    for item in nb.dcim.inventory_items.all():
        item.delete()


def delete_console_server_ports():
    """Remove all console server ports so their seed data can be recreated."""
    log.info("deleting all console server ports")
    for port in nb.dcim.console_server_ports.all():
        port.delete()


def delete_console_ports():
    """Remove all console ports so their seed data can be recreated."""
    log.info("deleting all console ports")
    for port in nb.dcim.console_ports.all():
        port.delete()


def main():
    """Connect to NetBox, prompt for an action, then manage selected data."""
    parser = argparse.ArgumentParser(
        description="Populate or clean up the NetBox test data."
    )
    parser.add_argument("--regions", action="store_true")
    parser.add_argument("--tenants", action="store_true")
    parser.add_argument("--sites", action="store_true")
    parser.add_argument("--racks", action="store_true")
    parser.add_argument("--manufacturers", action="store_true")
    parser.add_argument("--tags", action="store_true")
    parser.add_argument("--platforms", action="store_true")
    parser.add_argument("--device-types", action="store_true")
    parser.add_argument("--device-roles", action="store_true")
    parser.add_argument("--vrf", "--vrfs", dest="vrfs", action="store_true")
    parser.add_argument("--rir", action="store_true")
    parser.add_argument("--prefix-roles", action="store_true")
    parser.add_argument("--prefixes", action="store_true")
    parser.add_argument("--ip-addresses", action="store_true")
    parser.add_argument("--vlans", action="store_true")
    parser.add_argument("--vlan-groups", action="store_true")
    parser.add_argument("--devices", action="store_true")
    parser.add_argument("--interfaces", action="store_true")
    parser.add_argument("--mac-addresses", action="store_true")
    parser.add_argument("--power-outlet-ports", action="store_true")
    parser.add_argument("--power-ports", action="store_true")
    parser.add_argument("--inventory-item-roles", action="store_true")
    parser.add_argument("--inventory-items", action="store_true")
    parser.add_argument("--console-server-ports", action="store_true")
    parser.add_argument("--console-ports", action="store_true")
    parser.add_argument("--connections", action="store_true")
    parser.add_argument("--circuit-providers", action="store_true")
    parser.add_argument("--circuit-provider-networks", action="store_true")
    parser.add_argument("--circuit-provider-accounts", action="store_true")
    parser.add_argument("--circuit-types", action="store_true")
    parser.add_argument("--circuits", action="store_true")
    parser.add_argument("--config-templates", action="store_true")
    parser.add_argument("--custom-fields", action="store_true")
    parser.add_argument("--bgp-asn", action="store_true")
    parser.add_argument("--bgp-peer-groups", action="store_true")
    parser.add_argument("--bgp-peerings", action="store_true")
    parser.add_argument("--vrrp", action="store_true")
    args = parser.parse_args()
    try:
        nb = pynetbox.api(url=NB_URL, token=NB_API_TOKEN, threading=True)
        # request status to verify that Netbox is reachable,
        # raises ConnectionError if Netbox is not reachable
        _ = nb.status()
        globals()["nb"] = nb
        NB_VERSION = float(".".join(nb.version.split(".")[:2]))
        globals()["NB_VERSION"] = NB_VERSION
        print(f"Populating Netbox with data, Netbox version: {NB_VERSION}")
    except Exception as e:
        log.exception(
            f"netbox_data failed to instantiate pynetbox.api object, "
            f"Netbox url '{NB_URL}', token ends with '..{NB_API_TOKEN[-6:]}', error '{e}'"
        )
        raise SystemExit()
    todo = input("""Select what to do with Netbox:
1 - cleanup
2 - populate
3 - cleanup first, next populate
[1,2,3]: """)
    if not any(vars(args).values()):
        if todo == "1":
            clean_up_netbox()
        elif todo == "2":
            populate_netbox()
        elif todo == "3":
            clean_up_netbox()
            populate_netbox()
        return

    if todo in ("1", "3"):
        if args.bgp_peerings:
            delete_bgp_peerings()
        if args.custom_fields:
            delete_custom_fields()
        if args.bgp_peer_groups:
            delete_bgp_peer_groups()
        if args.bgp_asn:
            delete_bgp_asn()
        if args.connections:
            delete_connections()
        if args.circuits:
            delete_circuits()
        if args.circuit_provider_accounts:
            delete_circuit_provider_accounts()
        if args.circuit_provider_networks:
            delete_circuit_provider_networks()
        if args.circuit_providers:
            delete_circuit_providers()
        if args.circuit_types:
            delete_circuit_types()
        if args.mac_addresses:
            delete_mac_addresses()
        if args.interfaces:
            delete_interfaces()
        if args.devices:
            delete_devices()
        if args.prefixes:
            delete_prefixes()
        if args.prefix_roles:
            delete_prefix_roles()
        if args.ip_addresses:
            delete_ip_addresses()
        if args.vrrp:
            delete_vrrp()
        if args.vrfs:
            delete_vrfs()
        if args.vlans:
            delete_vlans()
        if args.vlan_groups:
            delete_vlan_groups()
        if args.device_roles:
            delete_device_roles()
        if args.device_types:
            delete_device_types()
        if args.platforms:
            delete_platforms()
        if args.manufacturers:
            delete_manufacturers()
        if args.tags:
            delete_tags()
        if args.power_outlet_ports:
            delete_power_outlet_ports()
        if args.power_ports:
            delete_power_ports()
        if args.inventory_items:
            delete_inventory_items()
        if args.inventory_item_roles:
            delete_inventory_items_roles()
        if args.console_server_ports:
            delete_console_server_ports()
        if args.console_ports:
            delete_console_ports()
        if args.rir:
            delete_rir()
        if args.config_templates:
            delete_config_templates()
        if args.racks:
            delete_racks()
        if args.sites:
            delete_sites()
        if args.regions:
            delete_regions()
        if args.tenants:
            delete_tenants()

    if todo in ("2", "3"):
        if args.regions:
            create_regions()
        if args.tenants:
            ceate_tenants()
        if args.sites:
            create_sites()
        if args.racks:
            create_racks()
        if args.manufacturers:
            create_manufacturers()
        if args.device_types:
            create_device_types()
        if args.device_roles:
            create_device_roles()
        if args.platforms:
            create_platforms()
        if args.vrfs:
            create_vrfs()
        if args.custom_fields:
            create_custom_fields()
        if args.rir:
            create_rir()
        if args.prefix_roles:
            create_prefix_roles()
        if args.prefixes:
            create_prefixes()
        if args.tags:
            create_tags()
        if args.devices:
            create_devices()
        if args.vlan_groups:
            create_vlan_groups()
        if args.vlans:
            create_vlans()
        if args.interfaces:
            create_interfaces()
        if args.vrrp:
            create_vrrp()
        if args.ip_addresses:
            create_ip_addresses()
        if args.mac_addresses:
            create_mac_addresses()
        if args.power_outlet_ports:
            create_power_outlet_ports()
        if args.power_ports:
            create_power_ports()
        if args.inventory_item_roles:
            create_inventory_items_roles()
        if args.inventory_items:
            create_inventory_items()
        if args.console_server_ports:
            create_console_server_ports()
        if args.console_ports:
            create_console_ports()
        if args.connections:
            create_connections()
        if args.circuit_providers:
            create_circuit_providers()
        if args.circuit_provider_networks:
            creat_circuit_provider_networks()
        if args.circuit_provider_accounts:
            create_circuit_provider_accounts()
        if args.circuit_types:
            create_circuit_types()
        if args.circuits:
            create_circuits()
        if args.config_templates:
            create_config_templates()
        if args.bgp_asn:
            create_bgp_asn()
        if args.bgp_peer_groups:
            create_bgp_peer_groups()
        if args.bgp_peerings:
            create_bgp_peerings()


if __name__ == "__main__":
    main()
