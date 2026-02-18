"""Simulated ONTAP cluster data model.

Generates a realistic two-node cluster with aggregates, volumes, SVMs,
disks, LIFs, shelves, and SnapMirror relationships.  Values are seeded
deterministically so restarts produce the same topology, but performance
counters and EMS events vary over time.
"""

import math
import random
import time
import uuid as _uuid
from typing import Optional


# ---------------------------------------------------------------------------
# Deterministic UUIDs from names
# ---------------------------------------------------------------------------

def _uuid5(name: str) -> str:
    return str(_uuid.uuid5(_uuid.NAMESPACE_DNS, f"ontap-mock.{name}"))


# ---------------------------------------------------------------------------
# Cluster topology
# ---------------------------------------------------------------------------

CLUSTER_NAME = "cluster1"
CLUSTER_UUID = _uuid5("cluster1")
ONTAP_VERSION = {
    "full": "NetApp Release 9.15.1: Thu May 23 04:20:00 UTC 2024",
    "generation": 9,
    "major": 15,
    "minor": 1,
}

NODES = [
    {
        "name": "cluster1-01",
        "uuid": _uuid5("cluster1-01"),
        "serial_number": "4082368-50-7",
        "model": "SIMBOX",
        "location": "Lab Rack 1",
        "uptime": 3_888_000,  # 45 days in seconds
    },
    {
        "name": "cluster1-02",
        "uuid": _uuid5("cluster1-02"),
        "serial_number": "4082368-50-8",
        "model": "SIMBOX",
        "location": "Lab Rack 1",
        "uptime": 3_888_000,
    },
]

SVMS = [
    {"name": "svm_prod", "uuid": _uuid5("svm_prod"), "subtype": "default",
     "state": "running", "protocols": ["nfs", "cifs", "iscsi"]},
    {"name": "svm_dr", "uuid": _uuid5("svm_dr"), "subtype": "dp_destination",
     "state": "running", "protocols": ["nfs"]},
]


# ---------------------------------------------------------------------------
# Disks — 28 per node (shelf 0), typical simulator layout
# ---------------------------------------------------------------------------

DISK_VENDORS = ["NETAPP", "NETAPP"]
DISK_MODELS = ["X421_FAL12450A10", "X421_FAL12450A10"]


def _make_disks():
    disks = []
    for node_idx, node in enumerate(NODES):
        adapter = f"0{chr(97 + node_idx)}"  # 0a, 0b
        for shelf in range(1):
            for bay in range(28):
                name = f"{adapter}.{shelf}.{bay}"
                disk = {
                    "name": name,
                    "uuid": _uuid5(f"disk-{name}"),
                    "serial_number": f"S3F1N{node_idx}{shelf:02d}{bay:02d}",
                    "model": DISK_MODELS[node_idx % len(DISK_MODELS)],
                    "vendor": DISK_VENDORS[node_idx % len(DISK_VENDORS)],
                    "type": "ssd",
                    "class": "virtual",
                    "usable_size": 1_073_741_824,  # 1 GB per sim disk
                    "rpm": 0,
                    "state": "present",
                    "container_type": "aggregate" if bay < 24 else "spare",
                    "node": node["name"],
                    "node_uuid": node["uuid"],
                    "pool": "pool0",
                }
                disks.append(disk)
    return disks


DISKS = _make_disks()


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------

AGGREGATES = [
    {
        "name": "aggr1_node1",
        "uuid": _uuid5("aggr1_node1"),
        "node": NODES[0]["name"],
        "node_uuid": NODES[0]["uuid"],
        "state": "online",
        "space": {
            "block_storage": {
                "size": 23_622_320_128,          # ~22 GB
                "available": 8_589_934_592,       # ~8 GB free
                "used": 15_032_385_536,
                "full_threshold_percent": 98,
            },
            "efficiency": {
                "savings": 4_294_967_296,
                "ratio": 1.4,
                "logical_used": 21_030_139_904,
            },
        },
        "block_storage": {
            "primary": {
                "disk_count": 24,
                "raid_size": 12,
                "raid_type": "raid_dp",
                "disk_type": "ssd",
                "disk_class": "virtual",
            }
        },
    },
    {
        "name": "aggr1_node2",
        "uuid": _uuid5("aggr1_node2"),
        "node": NODES[1]["name"],
        "node_uuid": NODES[1]["uuid"],
        "state": "online",
        "space": {
            "block_storage": {
                "size": 23_622_320_128,
                "available": 12_884_901_888,      # ~12 GB free
                "used": 10_737_418_240,
                "full_threshold_percent": 98,
            },
            "efficiency": {
                "savings": 2_147_483_648,
                "ratio": 1.2,
                "logical_used": 12_884_901_888,
            },
        },
        "block_storage": {
            "primary": {
                "disk_count": 24,
                "raid_size": 12,
                "raid_type": "raid_dp",
                "disk_type": "ssd",
                "disk_class": "virtual",
            }
        },
    },
]

# Root aggregates (small, one per node)
for i, node in enumerate(NODES):
    AGGREGATES.append({
        "name": f"aggr0_node{i+1}",
        "uuid": _uuid5(f"aggr0_node{i+1}"),
        "node": node["name"],
        "node_uuid": node["uuid"],
        "state": "online",
        "space": {
            "block_storage": {
                "size": 1_073_741_824,
                "available": 536_870_912,
                "used": 536_870_912,
                "full_threshold_percent": 95,
            },
            "efficiency": {"savings": 0, "ratio": 1.0, "logical_used": 536_870_912},
        },
        "block_storage": {
            "primary": {
                "disk_count": 3,
                "raid_size": 3,
                "raid_type": "raid4",
                "disk_type": "ssd",
                "disk_class": "virtual",
            }
        },
    })


# ---------------------------------------------------------------------------
# Volumes
# ---------------------------------------------------------------------------

VOLUMES = [
    # Production SVM volumes on aggr1_node1
    {
        "name": "vol_data01",
        "uuid": _uuid5("vol_data01"),
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "aggregates": [{"name": "aggr1_node1", "uuid": _uuid5("aggr1_node1")}],
        "state": "online",
        "style": "flexvol",
        "type": "rw",
        "size": 5_368_709_120,            # 5 GB
        "space": {
            "available": 1_610_612_736,    # 1.5 GB free — 70% full
            "used": 3_758_096_384,
            "percent_used": 70,
            "physical_used": 3_221_225_472,
            "snapshot": {"used": 536_870_912, "reserve_percent": 5},
            "logical_space": {"used": 4_294_967_296, "reporting": True, "enforcement": False},
        },
        "nas": {"path": "/data01", "security_style": "unix", "export_policy": {"name": "default"}},
        "encryption": {"enabled": False},
        "autosize": {"mode": "grow_shrink", "grow_threshold_percent": 85, "shrink_threshold_percent": 50,
                      "maximum": 10_737_418_240},
        "snapshot_policy": {"name": "default"},
    },
    {
        "name": "vol_data02",
        "uuid": _uuid5("vol_data02"),
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "aggregates": [{"name": "aggr1_node1", "uuid": _uuid5("aggr1_node1")}],
        "state": "online",
        "style": "flexvol",
        "type": "rw",
        "size": 3_221_225_472,            # 3 GB
        "space": {
            "available": 2_147_483_648,
            "used": 1_073_741_824,
            "percent_used": 33,
            "physical_used": 966_367_641,
            "snapshot": {"used": 107_374_182, "reserve_percent": 5},
            "logical_space": {"used": 1_073_741_824, "reporting": True, "enforcement": False},
        },
        "nas": {"path": "/data02", "security_style": "unix", "export_policy": {"name": "default"}},
        "encryption": {"enabled": False},
        "autosize": {"mode": "off"},
        "snapshot_policy": {"name": "default"},
    },
    {
        "name": "vol_logs",
        "uuid": _uuid5("vol_logs"),
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "aggregates": [{"name": "aggr1_node1", "uuid": _uuid5("aggr1_node1")}],
        "state": "online",
        "style": "flexvol",
        "type": "rw",
        "size": 2_147_483_648,            # 2 GB
        "space": {
            "available": 214_748_364,      # ~10% free — nearly full!
            "used": 1_932_735_283,
            "percent_used": 90,
            "physical_used": 1_825_361_100,
            "snapshot": {"used": 214_748_364, "reserve_percent": 5},
            "logical_space": {"used": 1_932_735_283, "reporting": True, "enforcement": False},
        },
        "nas": {"path": "/logs", "security_style": "unix", "export_policy": {"name": "default"}},
        "encryption": {"enabled": False},
        "autosize": {"mode": "grow", "grow_threshold_percent": 85, "maximum": 4_294_967_296},
        "snapshot_policy": {"name": "default"},
    },
    {
        "name": "vol_cifs_share",
        "uuid": _uuid5("vol_cifs_share"),
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "aggregates": [{"name": "aggr1_node2", "uuid": _uuid5("aggr1_node2")}],
        "state": "online",
        "style": "flexvol",
        "type": "rw",
        "size": 5_368_709_120,
        "space": {
            "available": 3_758_096_384,
            "used": 1_610_612_736,
            "percent_used": 30,
            "physical_used": 1_503_238_553,
            "snapshot": {"used": 107_374_182, "reserve_percent": 5},
            "logical_space": {"used": 1_610_612_736, "reporting": True, "enforcement": False},
        },
        "nas": {"path": "/cifs_share", "security_style": "ntfs", "export_policy": {"name": "default"}},
        "encryption": {"enabled": False},
        "autosize": {"mode": "off"},
        "snapshot_policy": {"name": "default"},
    },
    # DR SVM — SnapMirror destination
    {
        "name": "vol_data01_mirror",
        "uuid": _uuid5("vol_data01_mirror"),
        "svm": {"name": "svm_dr", "uuid": _uuid5("svm_dr")},
        "aggregates": [{"name": "aggr1_node2", "uuid": _uuid5("aggr1_node2")}],
        "state": "online",
        "style": "flexvol",
        "type": "dp",
        "size": 5_368_709_120,
        "space": {
            "available": 1_610_612_736,
            "used": 3_758_096_384,
            "percent_used": 70,
            "physical_used": 3_221_225_472,
            "snapshot": {"used": 536_870_912, "reserve_percent": 5},
            "logical_space": {"used": 4_294_967_296, "reporting": True, "enforcement": False},
        },
        "nas": {"path": "/data01_mirror", "security_style": "unix", "export_policy": {"name": "default"}},
        "encryption": {"enabled": False},
        "autosize": {"mode": "off"},
        "snapshot_policy": {"name": "none"},
    },
]

# Root volumes (one per SVM, plus cluster root)
for svm in SVMS:
    VOLUMES.append({
        "name": f"{svm['name']}_root",
        "uuid": _uuid5(f"{svm['name']}_root"),
        "svm": {"name": svm["name"], "uuid": svm["uuid"]},
        "aggregates": [{"name": "aggr1_node1", "uuid": _uuid5("aggr1_node1")}],
        "state": "online",
        "style": "flexvol",
        "type": "rw",
        "size": 20_971_520,
        "space": {
            "available": 16_777_216,
            "used": 4_194_304,
            "percent_used": 20,
            "physical_used": 4_194_304,
            "snapshot": {"used": 0, "reserve_percent": 0},
            "logical_space": {"used": 4_194_304, "reporting": False, "enforcement": False},
        },
        "nas": {"path": "/"},
        "encryption": {"enabled": False},
        "autosize": {"mode": "off"},
        "snapshot_policy": {"name": "none"},
    })


# ---------------------------------------------------------------------------
# Network interfaces (LIFs)
# ---------------------------------------------------------------------------

LIFS = [
    # Cluster management
    {
        "name": "cluster_mgmt",
        "uuid": _uuid5("cluster_mgmt"),
        "scope": "cluster",
        "ip": {"address": "192.168.1.100", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": CLUSTER_NAME},
        "services": ["management_https", "management_ssh", "management_snmp"],
        "location": {
            "node": {"name": NODES[0]["name"]},
            "home_node": {"name": NODES[0]["name"]},
            "home_port": {"name": "e0c", "node": {"name": NODES[0]["name"]}},
            "is_home": True,
        },
    },
    # Node management LIFs
    {
        "name": "cluster1-01_mgmt1",
        "uuid": _uuid5("cluster1-01_mgmt1"),
        "scope": "cluster",
        "ip": {"address": "192.168.1.101", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": CLUSTER_NAME},
        "services": ["management_https", "management_ssh"],
        "location": {
            "node": {"name": NODES[0]["name"]},
            "home_node": {"name": NODES[0]["name"]},
            "home_port": {"name": "e0c", "node": {"name": NODES[0]["name"]}},
            "is_home": True,
        },
    },
    {
        "name": "cluster1-02_mgmt1",
        "uuid": _uuid5("cluster1-02_mgmt1"),
        "scope": "cluster",
        "ip": {"address": "192.168.1.102", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": CLUSTER_NAME},
        "services": ["management_https", "management_ssh"],
        "location": {
            "node": {"name": NODES[1]["name"]},
            "home_node": {"name": NODES[1]["name"]},
            "home_port": {"name": "e0c", "node": {"name": NODES[1]["name"]}},
            "is_home": True,
        },
    },
    # SVM data LIFs
    {
        "name": "svm_prod_nfs_lif1",
        "uuid": _uuid5("svm_prod_nfs_lif1"),
        "scope": "svm",
        "ip": {"address": "192.168.1.110", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "services": ["data_nfs", "data_cifs"],
        "location": {
            "node": {"name": NODES[0]["name"]},
            "home_node": {"name": NODES[0]["name"]},
            "home_port": {"name": "e0d", "node": {"name": NODES[0]["name"]}},
            "is_home": True,
        },
    },
    {
        "name": "svm_prod_nfs_lif2",
        "uuid": _uuid5("svm_prod_nfs_lif2"),
        "scope": "svm",
        "ip": {"address": "192.168.1.111", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "services": ["data_nfs", "data_cifs"],
        "location": {
            "node": {"name": NODES[1]["name"]},
            "home_node": {"name": NODES[1]["name"]},
            "home_port": {"name": "e0d", "node": {"name": NODES[1]["name"]}},
            "is_home": True,
        },
    },
    {
        "name": "svm_prod_iscsi_lif1",
        "uuid": _uuid5("svm_prod_iscsi_lif1"),
        "scope": "svm",
        "ip": {"address": "192.168.1.120", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
        "services": ["data_iscsi"],
        "location": {
            "node": {"name": NODES[0]["name"]},
            "home_node": {"name": NODES[0]["name"]},
            "home_port": {"name": "e0e", "node": {"name": NODES[0]["name"]}},
            "is_home": True,
        },
    },
    {
        "name": "svm_dr_nfs_lif1",
        "uuid": _uuid5("svm_dr_nfs_lif1"),
        "scope": "svm",
        "ip": {"address": "192.168.1.130", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": "svm_dr", "uuid": _uuid5("svm_dr")},
        "services": ["data_nfs"],
        "location": {
            "node": {"name": NODES[1]["name"]},
            "home_node": {"name": NODES[1]["name"]},
            "home_port": {"name": "e0d", "node": {"name": NODES[1]["name"]}},
            "is_home": True,
        },
    },
    # Intercluster LIFs (for SnapMirror)
    {
        "name": "cluster1-01_ic1",
        "uuid": _uuid5("cluster1-01_ic1"),
        "scope": "cluster",
        "ip": {"address": "192.168.1.141", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": CLUSTER_NAME},
        "services": ["intercluster_core"],
        "location": {
            "node": {"name": NODES[0]["name"]},
            "home_node": {"name": NODES[0]["name"]},
            "home_port": {"name": "e0f", "node": {"name": NODES[0]["name"]}},
            "is_home": True,
        },
    },
    {
        "name": "cluster1-02_ic1",
        "uuid": _uuid5("cluster1-02_ic1"),
        "scope": "cluster",
        "ip": {"address": "192.168.1.142", "netmask": 24, "family": "ipv4"},
        "enabled": True,
        "state": "up",
        "svm": {"name": CLUSTER_NAME},
        "services": ["intercluster_core"],
        "location": {
            "node": {"name": NODES[1]["name"]},
            "home_node": {"name": NODES[1]["name"]},
            "home_port": {"name": "e0f", "node": {"name": NODES[1]["name"]}},
            "is_home": True,
        },
    },
]


# ---------------------------------------------------------------------------
# Performance counter helpers
# ---------------------------------------------------------------------------

_rng = random.Random(42)
_start_time = time.time()


def _jitter(base: float, pct: float = 0.15) -> float:
    """Return base +/- pct with time-varying noise."""
    t = time.time() - _start_time
    drift = math.sin(t / 60) * base * pct * 0.5
    noise = _rng.gauss(0, base * pct * 0.5)
    return max(0, base + drift + noise)


def node_counters(node_name: str) -> dict:
    is_primary = node_name == NODES[0]["name"]
    base_ops = 1500 if is_primary else 800
    return {
        "id": node_name,
        "properties": [
            {"name": "node.name", "value": node_name},
        ],
        "counters": [
            {"name": "cpu_busy", "value": int(_jitter(35 if is_primary else 22))},
            {"name": "total_ops", "value": int(_jitter(base_ops))},
            {"name": "nfs_ops", "value": int(_jitter(base_ops * 0.6))},
            {"name": "cifs_ops", "value": int(_jitter(base_ops * 0.25))},
            {"name": "iscsi_ops", "value": int(_jitter(base_ops * 0.1))},
            {"name": "fcp_ops", "value": 0},
            {"name": "total_latency", "value": int(_jitter(2500))},  # microseconds
            {"name": "total_data", "value": int(_jitter(52_428_800))},  # bytes/s ~50 MB/s
            {"name": "memory", "value": int(_jitter(68, 0.02))},  # percent
        ],
    }


def volume_counters(vol: dict) -> dict:
    is_active = vol["type"] == "rw" and vol["name"] not in ("svm_prod_root", "svm_dr_root")
    base_iops = 400 if is_active else 5
    base_latency = 1800 if is_active else 500  # microseconds
    base_throughput = 20_971_520 if is_active else 102_400  # bytes/s
    return {
        "id": vol["uuid"],
        "properties": [
            {"name": "node.name", "value": vol["aggregates"][0]["name"].replace("aggr1_", "cluster1-0").replace("aggr0_", "cluster1-0")},
            {"name": "svm.name", "value": vol["svm"]["name"]},
            {"name": "volume.name", "value": vol["name"]},
        ],
        "counters": [
            {"name": "read_ops", "value": int(_jitter(base_iops * 0.6))},
            {"name": "write_ops", "value": int(_jitter(base_iops * 0.35))},
            {"name": "other_ops", "value": int(_jitter(base_iops * 0.05))},
            {"name": "total_ops", "value": int(_jitter(base_iops))},
            {"name": "read_latency", "value": int(_jitter(base_latency * 0.8))},
            {"name": "write_latency", "value": int(_jitter(base_latency * 1.2))},
            {"name": "average_latency", "value": int(_jitter(base_latency))},
            {"name": "read_data", "value": int(_jitter(base_throughput * 0.6))},
            {"name": "write_data", "value": int(_jitter(base_throughput * 0.35))},
            {"name": "total_data", "value": int(_jitter(base_throughput))},
        ],
    }


# ---------------------------------------------------------------------------
# SnapMirror relationships
# ---------------------------------------------------------------------------

SNAPMIRROR_RELATIONSHIPS = [
    {
        "uuid": _uuid5("snapmirror-vol_data01"),
        "source": {
            "path": "svm_prod:vol_data01",
            "svm": {"name": "svm_prod", "uuid": _uuid5("svm_prod")},
            "cluster": {"name": CLUSTER_NAME, "uuid": CLUSTER_UUID},
        },
        "destination": {
            "path": "svm_dr:vol_data01_mirror",
            "svm": {"name": "svm_dr", "uuid": _uuid5("svm_dr")},
            "cluster": {"name": CLUSTER_NAME, "uuid": CLUSTER_UUID},
        },
        "state": "snapmirrored",
        "policy": {"name": "MirrorAllSnapshots", "type": "async"},
        "healthy": True,
        "transfer_schedule": {"name": "hourly"},
        "lag_time": "PT1H5M",  # ISO 8601 duration
        "transfer": {
            "state": "success",
            "bytes_transferred": 536_870_912,
            "total_duration": "PT45S",
            "end_time": None,  # filled dynamically
        },
        "exported_snapshot": "hourly.2026-02-18_1400",
    },
]


def snapmirror_relationships() -> list[dict]:
    """Return SnapMirror relationships with dynamic timestamps."""
    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)
    results = []
    for rel in SNAPMIRROR_RELATIONSHIPS:
        r = {**rel}
        r["transfer"] = {**rel["transfer"]}
        r["transfer"]["end_time"] = (now - timedelta(minutes=int(_jitter(65, 0.3)))).isoformat()
        lag_minutes = int(_jitter(65, 0.3))
        r["lag_time"] = f"PT{lag_minutes}M"
        results.append(r)
    return results


# ---------------------------------------------------------------------------
# Disk shelves
# ---------------------------------------------------------------------------

SHELVES = [
    {
        "uid": _uuid5("shelf-0a.0"),
        "id": "1",
        "name": "1.0",
        "serial_number": "SHF0120238765",
        "model": "DS2246",
        "module_type": "iom6",
        "state": "ok",
        "connection_type": "sas",
        "disk_count": 28,
        "paths": [
            {"name": f"0a.{NODES[0]['name']}", "node": {"name": NODES[0]["name"]}},
        ],
        "bays": [{"id": i, "has_disk": True, "type": "single_disk", "state": "ok"} for i in range(28)],
        "frus": {
            "fans": [
                {"id": 1, "state": "ok", "rpm": 3100, "location": "rear left"},
                {"id": 2, "state": "ok", "rpm": 3050, "location": "rear right"},
                {"id": 3, "state": "ok", "rpm": 3080, "location": "rear center"},
                {"id": 4, "state": "ok", "rpm": 3120, "location": "front left"},
            ],
            "power_supplies": [
                {"id": 1, "state": "ok", "model": "PSU-580W", "firmware_version": "020F", "location": "left"},
                {"id": 2, "state": "ok", "model": "PSU-580W", "firmware_version": "020F", "location": "right"},
            ],
            "temperature_sensors": [
                {"id": 1, "threshold": {"high": {"critical": 52}, "low": {"critical": 0}},
                 "ambient": True, "location": "inlet left"},
                {"id": 2, "threshold": {"high": {"critical": 52}, "low": {"critical": 0}},
                 "ambient": True, "location": "inlet right"},
                {"id": 3, "threshold": {"high": {"critical": 70}, "low": {"critical": 0}},
                 "ambient": False, "location": "outlet"},
                {"id": 4, "threshold": {"high": {"critical": 70}, "low": {"critical": 0}},
                 "ambient": False, "location": "internal"},
            ],
            "io_modules": [
                {"id": 1, "state": "ok", "firmware_version": "0191", "location": "A"},
                {"id": 2, "state": "ok", "firmware_version": "0191", "location": "B"},
            ],
        },
    },
    {
        "uid": _uuid5("shelf-0b.0"),
        "id": "2",
        "name": "2.0",
        "serial_number": "SHF0120238766",
        "model": "DS2246",
        "module_type": "iom6",
        "state": "ok",
        "connection_type": "sas",
        "disk_count": 28,
        "paths": [
            {"name": f"0b.{NODES[1]['name']}", "node": {"name": NODES[1]["name"]}},
        ],
        "bays": [{"id": i, "has_disk": True, "type": "single_disk", "state": "ok"} for i in range(28)],
        "frus": {
            "fans": [
                {"id": 1, "state": "ok", "rpm": 3090, "location": "rear left"},
                {"id": 2, "state": "ok", "rpm": 3060, "location": "rear right"},
                {"id": 3, "state": "ok", "rpm": 3070, "location": "rear center"},
                {"id": 4, "state": "ok", "rpm": 3110, "location": "front left"},
            ],
            "power_supplies": [
                {"id": 1, "state": "ok", "model": "PSU-580W", "firmware_version": "020F", "location": "left"},
                {"id": 2, "state": "ok", "model": "PSU-580W", "firmware_version": "020F", "location": "right"},
            ],
            "temperature_sensors": [
                {"id": 1, "threshold": {"high": {"critical": 52}, "low": {"critical": 0}},
                 "ambient": True, "location": "inlet left"},
                {"id": 2, "threshold": {"high": {"critical": 52}, "low": {"critical": 0}},
                 "ambient": True, "location": "inlet right"},
                {"id": 3, "threshold": {"high": {"critical": 70}, "low": {"critical": 0}},
                 "ambient": False, "location": "outlet"},
                {"id": 4, "threshold": {"high": {"critical": 70}, "low": {"critical": 0}},
                 "ambient": False, "location": "internal"},
            ],
            "io_modules": [
                {"id": 1, "state": "ok", "firmware_version": "0191", "location": "A"},
                {"id": 2, "state": "ok", "firmware_version": "0191", "location": "B"},
            ],
        },
    },
]


def shelf_with_live_temps(shelf: dict) -> dict:
    """Return shelf data with jittered temperature readings."""
    s = {**shelf}
    s["frus"] = {**shelf["frus"]}
    temps = []
    for sensor in shelf["frus"]["temperature_sensors"]:
        t = {**sensor}
        base = 24 if sensor["ambient"] else 38
        t["temperature"] = round(_jitter(base, 0.08), 1)
        temps.append(t)
    s["frus"]["temperature_sensors"] = temps
    fans = []
    for fan in shelf["frus"]["fans"]:
        f = {**fan}
        f["rpm"] = int(_jitter(fan["rpm"], 0.03))
        fans.append(f)
    s["frus"]["fans"] = fans
    return s


# ---------------------------------------------------------------------------
# Additional counter table generators
# ---------------------------------------------------------------------------

def disk_counters(disk: dict) -> dict:
    is_data = disk["container_type"] == "aggregate"
    base_busy = 25 if is_data else 2
    return {
        "id": disk["name"],
        "properties": [
            {"name": "disk.name", "value": disk["name"]},
            {"name": "node.name", "value": disk["node"]},
        ],
        "counters": [
            {"name": "disk_busy", "value": int(_jitter(base_busy))},
            {"name": "user_read_blocks", "value": int(_jitter(5000 if is_data else 50))},
            {"name": "user_write_blocks", "value": int(_jitter(3000 if is_data else 20))},
            {"name": "cp_read_blocks", "value": int(_jitter(800 if is_data else 5))},
            {"name": "io_pending", "value": int(_jitter(2 if is_data else 0))},
            {"name": "average_latency", "value": int(_jitter(1200 if is_data else 400))},
        ],
    }


def aggregate_counters(aggr: dict) -> dict:
    is_root = aggr["name"].startswith("aggr0")
    base_busy = 8 if is_root else 30
    return {
        "id": aggr["uuid"],
        "properties": [
            {"name": "aggregate.name", "value": aggr["name"]},
            {"name": "node.name", "value": aggr["node"]},
        ],
        "counters": [
            {"name": "disk_busy", "value": int(_jitter(base_busy))},
            {"name": "total_transfers", "value": int(_jitter(800 if not is_root else 50))},
            {"name": "user_reads", "value": int(_jitter(400 if not is_root else 20))},
            {"name": "user_writes", "value": int(_jitter(350 if not is_root else 15))},
            {"name": "cp_reads", "value": int(_jitter(50 if not is_root else 5))},
            {"name": "total_data", "value": int(_jitter(20_971_520 if not is_root else 512_000))},
        ],
    }


def lif_counters(lif: dict) -> dict:
    is_data = "data_nfs" in lif.get("services", []) or "data_cifs" in lif.get("services", [])
    base_bytes = 10_485_760 if is_data else 102_400
    return {
        "id": lif["uuid"],
        "properties": [
            {"name": "lif.name", "value": lif["name"]},
            {"name": "node.name", "value": lif["location"]["node"]["name"]},
            {"name": "svm.name", "value": lif["svm"]["name"]},
        ],
        "counters": [
            {"name": "recv_data", "value": int(_jitter(base_bytes * 0.6))},
            {"name": "sent_data", "value": int(_jitter(base_bytes * 0.4))},
            {"name": "recv_errors", "value": 0},
            {"name": "sent_errors", "value": 0},
            {"name": "recv_packets", "value": int(_jitter(8000 if is_data else 100))},
            {"name": "sent_packets", "value": int(_jitter(6000 if is_data else 80))},
        ],
    }


def wafl_counters(node_name: str) -> dict:
    return {
        "id": node_name,
        "properties": [
            {"name": "node.name", "value": node_name},
        ],
        "counters": [
            {"name": "reads_from_cache", "value": int(_jitter(12000))},
            {"name": "reads_from_disk", "value": int(_jitter(3000))},
            {"name": "reads_from_external_cache", "value": int(_jitter(500))},
            {"name": "cp_count", "value": int(_jitter(150, 0.1))},
            {"name": "wafl_memory_used", "value": int(_jitter(72, 0.05))},  # percent
            {"name": "wafl_memory_free", "value": int(_jitter(28, 0.05))},
        ],
    }
