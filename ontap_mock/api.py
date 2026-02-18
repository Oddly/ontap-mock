"""ONTAP REST API mock server.

Serves endpoints matching the real ONTAP 9.15.1 REST API JSON schemas.
"""

import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from . import model
from .ems_store import ems_store

app = FastAPI(title="ONTAP Mock API", version="9.15.1")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _self_link(request: Request) -> dict:
    return {"self": {"href": str(request.url)}}


def _hal_self(request: Request, item: dict) -> dict:
    """Add _links.self to an item."""
    item = dict(item)
    item["_links"] = _self_link(request)
    return item


# ---------------------------------------------------------------------------
# GET /api/cluster
# ---------------------------------------------------------------------------

@app.get("/api/cluster")
def get_cluster(request: Request):
    now = datetime.now(timezone.utc)
    boot = now.timestamp() - model.NODES[0]["uptime"]
    return {
        "name": model.CLUSTER_NAME,
        "uuid": model.CLUSTER_UUID,
        "location": "Lab Rack 1",
        "contact": "admin@lab.local",
        "version": model.ONTAP_VERSION,
        "dns_domains": ["lab.local"],
        "name_servers": ["192.168.1.1"],
        "ntp_servers": ["pool.ntp.org"],
        "timezone": {"name": "Etc/UTC"},
        "san_optimized": False,
        "management_interfaces": [
            {"ip": {"address": "192.168.1.100"}},
        ],
        "metric": {
            "timestamp": now.isoformat(),
            "duration": "PT15S",
            "status": "ok",
            "iops": {"read": 900, "write": 500, "other": 100, "total": 1500},
            "latency": {"read": 1400, "write": 2100, "other": 300, "total": 1800},
            "throughput": {"read": 31_457_280, "write": 15_728_640, "other": 1_048_576, "total": 48_234_496},
        },
        "_links": _self_link(request),
    }


# ---------------------------------------------------------------------------
# GET /api/cluster/nodes
# ---------------------------------------------------------------------------

@app.get("/api/cluster/nodes")
def get_nodes(request: Request, fields: Optional[str] = None):
    records = []
    for node in model.NODES:
        rec = {
            "uuid": node["uuid"],
            "name": node["name"],
            "_links": {"self": {"href": f"/api/cluster/nodes/{node['uuid']}"}},
        }
        if fields and "*" in fields:
            rec.update({
                "serial_number": node["serial_number"],
                "model": node["model"],
                "location": node["location"],
                "uptime": node["uptime"],
                "state": "up",
                "membership": "available",
                "cluster_name": model.CLUSTER_NAME,
                "version": model.ONTAP_VERSION,
                "ha": {
                    "enabled": True,
                    "auto_giveback": True,
                    "partners": [{"name": p["name"], "uuid": p["uuid"]}
                                 for p in model.NODES if p["name"] != node["name"]],
                    "takeover": {"state": "not_attempted"},
                    "giveback": {"state": "nothing_to_giveback"},
                },
                "metric": {
                    "processor_utilization": model._jitter(35 if node == model.NODES[0] else 22),
                },
            })
        records.append(rec)
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# GET /api/support/ems/events
# ---------------------------------------------------------------------------

@app.get("/api/support/ems/events")
def get_ems_events(
    request: Request,
    fields: Optional[str] = None,
    max_records: int = Query(default=20, le=1000),
    message_name: Optional[str] = Query(default=None, alias="message.name"),
    message_severity: Optional[str] = Query(default=None, alias="message.severity"),
    order_by: Optional[str] = None,
):
    events = ems_store.get_events()

    if message_name:
        if "*" in message_name:
            prefix = message_name.replace("*", "")
            events = [e for e in events if e["message"]["name"].startswith(prefix)]
        else:
            events = [e for e in events if e["message"]["name"] == message_name]

    if message_severity:
        events = [e for e in events if e["message"]["severity"] == message_severity]

    events = events[-max_records:]

    return {
        "records": events,
        "num_records": len(events),
        "_links": _self_link(request),
    }


# ---------------------------------------------------------------------------
# GET /api/storage/volumes
# ---------------------------------------------------------------------------

@app.get("/api/storage/volumes")
def get_volumes(request: Request, fields: Optional[str] = None, svm_name: Optional[str] = Query(default=None, alias="svm.name")):
    records = []
    for vol in model.VOLUMES:
        if svm_name and vol["svm"]["name"] != svm_name:
            continue
        if fields and "*" in fields:
            rec = dict(vol)
            # add live metric snapshot
            counters = model.volume_counters(vol)
            cmap = {c["name"]: c["value"] for c in counters["counters"]}
            rec["metric"] = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "duration": "PT15S",
                "status": "ok",
                "iops": {
                    "read": cmap.get("read_ops", 0),
                    "write": cmap.get("write_ops", 0),
                    "other": cmap.get("other_ops", 0),
                    "total": cmap.get("total_ops", 0),
                },
                "latency": {
                    "read": cmap.get("read_latency", 0),
                    "write": cmap.get("write_latency", 0),
                    "other": 200,
                    "total": cmap.get("average_latency", 0),
                },
                "throughput": {
                    "read": cmap.get("read_data", 0),
                    "write": cmap.get("write_data", 0),
                    "other": 0,
                    "total": cmap.get("total_data", 0),
                },
            }
        else:
            rec = {"uuid": vol["uuid"], "name": vol["name"]}
        rec["_links"] = {"self": {"href": f"/api/storage/volumes/{vol['uuid']}"}}
        records.append(rec)
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# GET /api/storage/aggregates
# ---------------------------------------------------------------------------

@app.get("/api/storage/aggregates")
def get_aggregates(request: Request, fields: Optional[str] = None):
    records = []
    for aggr in model.AGGREGATES:
        if fields and "*" in fields:
            rec = dict(aggr)
        else:
            rec = {"uuid": aggr["uuid"], "name": aggr["name"]}
        rec["_links"] = {"self": {"href": f"/api/storage/aggregates/{aggr['uuid']}"}}
        records.append(rec)
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# GET /api/storage/disks
# ---------------------------------------------------------------------------

@app.get("/api/storage/disks")
def get_disks(request: Request, fields: Optional[str] = None):
    records = []
    for disk in model.DISKS:
        if fields and "*" in fields:
            rec = dict(disk)
        else:
            rec = {"name": disk["name"], "uuid": disk["uuid"]}
        rec["_links"] = {"self": {"href": f"/api/storage/disks/{disk['name']}"}}
        records.append(rec)
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# GET /api/network/ip/interfaces
# ---------------------------------------------------------------------------

@app.get("/api/network/ip/interfaces")
def get_lifs(request: Request, fields: Optional[str] = None):
    records = []
    for lif in model.LIFS:
        if fields and "*" in fields:
            rec = dict(lif)
        else:
            rec = {"uuid": lif["uuid"], "name": lif["name"]}
        rec["_links"] = {"self": {"href": f"/api/network/ip/interfaces/{lif['uuid']}"}}
        records.append(rec)
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# GET /api/svm/svms
# ---------------------------------------------------------------------------

@app.get("/api/svm/svms")
def get_svms(request: Request, fields: Optional[str] = None):
    records = []
    for svm in model.SVMS:
        if fields and "*" in fields:
            rec = dict(svm)
        else:
            rec = {"uuid": svm["uuid"], "name": svm["name"]}
        rec["_links"] = {"self": {"href": f"/api/svm/svms/{svm['uuid']}"}}
        records.append(rec)
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# GET /api/cluster/counter/tables
# GET /api/cluster/counter/tables/{name}/rows
# ---------------------------------------------------------------------------

COUNTER_TABLES = {
    "system:node": {
        "name": "system:node",
        "description": "System counters per node",
    },
    "volume": {
        "name": "volume",
        "description": "Volume counters",
    },
}


@app.get("/api/cluster/counter/tables")
def get_counter_tables(request: Request):
    records = [
        {"name": t["name"], "description": t["description"],
         "_links": {"self": {"href": f"/api/cluster/counter/tables/{t['name']}"}}}
        for t in COUNTER_TABLES.values()
    ]
    return {"records": records, "num_records": len(records), "_links": _self_link(request)}


@app.get("/api/cluster/counter/tables/{table_name}/rows")
def get_counter_rows(table_name: str, request: Request):
    if table_name == "system:node":
        rows = [model.node_counters(n["name"]) for n in model.NODES]
    elif table_name == "volume":
        rows = [model.volume_counters(v) for v in model.VOLUMES]
    else:
        return JSONResponse(status_code=404, content={"error": {"message": f"Table {table_name} not found"}})

    return {"records": rows, "num_records": len(rows), "_links": _self_link(request)}


# ---------------------------------------------------------------------------
# Catch-all for unimplemented endpoints
# ---------------------------------------------------------------------------

@app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "DELETE"])
def catch_all(path: str):
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "message": f"Endpoint /api/{path} is not implemented in this mock",
                "code": "4",
                "target": "uuid",
            }
        },
    )
