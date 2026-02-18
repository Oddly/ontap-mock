"""ONTAP REST API mock server.

Serves endpoints matching the real ONTAP 9.15.1 REST API JSON schemas.
Includes HTTP basic auth, cursor-based pagination, and single-resource GETs.
"""

import base64
import os
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlencode, urlparse, parse_qs

from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse

from . import model
from .ems_store import ems_store

app = FastAPI(title="ONTAP Mock API", version="9.15.1")

# ---------------------------------------------------------------------------
# Basic auth middleware
# ---------------------------------------------------------------------------

AUTH_USER = os.environ.get("API_USER", "admin")
AUTH_PASS = os.environ.get("API_PASS", "netapp123")


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    auth = request.headers.get("authorization", "")
    if auth.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth[6:]).decode()
            user, password = decoded.split(":", 1)
            if user == AUTH_USER and password == AUTH_PASS:
                return await call_next(request)
        except Exception:
            pass
    return JSONResponse(
        status_code=401,
        content={"error": {"message": "Authentication required", "code": "6"}},
        headers={"WWW-Authenticate": 'Basic realm="ONTAP"'},
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _self_link(request: Request) -> dict:
    return {"self": {"href": str(request.url)}}


def _paginate(records: list, request: Request, max_records: int = 20,
              start: int = 0) -> dict:
    """Apply cursor-based pagination to a record list."""
    page = records[start:start + max_records]
    links: dict = {"self": {"href": str(request.url)}}
    next_start = start + max_records
    if next_start < len(records):
        base = str(request.url).split("?")[0]
        params = dict(request.query_params)
        params["start"] = str(next_start)
        params["max_records"] = str(max_records)
        links["next"] = {"href": f"{base}?{urlencode(params)}"}
    return {
        "records": page,
        "num_records": len(page),
        "_links": links,
    }


def _find_by_uuid(collection: list, uuid: str, key: str = "uuid") -> Optional[dict]:
    for item in collection:
        if item.get(key) == uuid:
            return item
    return None


# ---------------------------------------------------------------------------
# GET /api/cluster
# ---------------------------------------------------------------------------

@app.get("/api/cluster")
def get_cluster(request: Request):
    now = datetime.now(timezone.utc)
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
# /api/cluster/nodes
# ---------------------------------------------------------------------------

def _expand_node(node: dict) -> dict:
    return {
        "uuid": node["uuid"],
        "name": node["name"],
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
    }


@app.get("/api/cluster/nodes")
def get_nodes(request: Request, fields: Optional[str] = None,
              max_records: int = Query(default=20, le=1000),
              start: int = Query(default=0, ge=0)):
    records = []
    for node in model.NODES:
        if fields and "*" in fields:
            rec = _expand_node(node)
        else:
            rec = {"uuid": node["uuid"], "name": node["name"]}
        rec["_links"] = {"self": {"href": f"/api/cluster/nodes/{node['uuid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/cluster/nodes/{uuid}")
def get_node(uuid: str, request: Request):
    node = _find_by_uuid(model.NODES, uuid)
    if not node:
        return JSONResponse(status_code=404, content={"error": {"message": "Node not found"}})
    rec = _expand_node(node)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/support/ems/events
# ---------------------------------------------------------------------------

@app.get("/api/support/ems/events")
def get_ems_events(
    request: Request,
    fields: Optional[str] = None,
    max_records: int = Query(default=20, le=1000),
    start: int = Query(default=0, ge=0),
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

    return _paginate(events, request, max_records, start)


# ---------------------------------------------------------------------------
# /api/storage/volumes
# ---------------------------------------------------------------------------

def _expand_volume(vol: dict) -> dict:
    rec = dict(vol)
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
    return rec


@app.get("/api/storage/volumes")
def get_volumes(request: Request, fields: Optional[str] = None,
                svm_name: Optional[str] = Query(default=None, alias="svm.name"),
                max_records: int = Query(default=20, le=1000),
                start: int = Query(default=0, ge=0)):
    records = []
    for vol in model.VOLUMES:
        if svm_name and vol["svm"]["name"] != svm_name:
            continue
        if fields and "*" in fields:
            rec = _expand_volume(vol)
        else:
            rec = {"uuid": vol["uuid"], "name": vol["name"]}
        rec["_links"] = {"self": {"href": f"/api/storage/volumes/{vol['uuid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/storage/volumes/{uuid}")
def get_volume(uuid: str, request: Request):
    vol = _find_by_uuid(model.VOLUMES, uuid)
    if not vol:
        return JSONResponse(status_code=404, content={"error": {"message": "Volume not found"}})
    rec = _expand_volume(vol)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/storage/aggregates
# ---------------------------------------------------------------------------

@app.get("/api/storage/aggregates")
def get_aggregates(request: Request, fields: Optional[str] = None,
                   max_records: int = Query(default=20, le=1000),
                   start: int = Query(default=0, ge=0)):
    records = []
    for aggr in model.AGGREGATES:
        if fields and "*" in fields:
            rec = dict(aggr)
        else:
            rec = {"uuid": aggr["uuid"], "name": aggr["name"]}
        rec["_links"] = {"self": {"href": f"/api/storage/aggregates/{aggr['uuid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/storage/aggregates/{uuid}")
def get_aggregate(uuid: str, request: Request):
    aggr = _find_by_uuid(model.AGGREGATES, uuid)
    if not aggr:
        return JSONResponse(status_code=404, content={"error": {"message": "Aggregate not found"}})
    rec = dict(aggr)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/storage/disks
# ---------------------------------------------------------------------------

@app.get("/api/storage/disks")
def get_disks(request: Request, fields: Optional[str] = None,
              max_records: int = Query(default=20, le=1000),
              start: int = Query(default=0, ge=0)):
    records = []
    for disk in model.DISKS:
        if fields and "*" in fields:
            rec = dict(disk)
        else:
            rec = {"name": disk["name"], "uuid": disk["uuid"]}
        rec["_links"] = {"self": {"href": f"/api/storage/disks/{disk['name']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/storage/disks/{name}")
def get_disk(name: str, request: Request):
    disk = _find_by_uuid(model.DISKS, name, key="name")
    if not disk:
        return JSONResponse(status_code=404, content={"error": {"message": "Disk not found"}})
    rec = dict(disk)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/storage/shelves
# ---------------------------------------------------------------------------

@app.get("/api/storage/shelves")
def get_shelves(request: Request, fields: Optional[str] = None,
                max_records: int = Query(default=20, le=1000),
                start: int = Query(default=0, ge=0)):
    records = []
    for shelf in model.SHELVES:
        if fields and "*" in fields:
            rec = model.shelf_with_live_temps(shelf)
        else:
            rec = {"uid": shelf["uid"], "id": shelf["id"], "name": shelf["name"]}
        rec["_links"] = {"self": {"href": f"/api/storage/shelves/{shelf['uid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/storage/shelves/{uid}")
def get_shelf(uid: str, request: Request):
    shelf = _find_by_uuid(model.SHELVES, uid, key="uid")
    if not shelf:
        return JSONResponse(status_code=404, content={"error": {"message": "Shelf not found"}})
    rec = model.shelf_with_live_temps(shelf)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/network/ip/interfaces
# ---------------------------------------------------------------------------

@app.get("/api/network/ip/interfaces")
def get_lifs(request: Request, fields: Optional[str] = None,
             max_records: int = Query(default=20, le=1000),
             start: int = Query(default=0, ge=0)):
    records = []
    for lif in model.LIFS:
        if fields and "*" in fields:
            rec = dict(lif)
        else:
            rec = {"uuid": lif["uuid"], "name": lif["name"]}
        rec["_links"] = {"self": {"href": f"/api/network/ip/interfaces/{lif['uuid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/network/ip/interfaces/{uuid}")
def get_lif(uuid: str, request: Request):
    lif = _find_by_uuid(model.LIFS, uuid)
    if not lif:
        return JSONResponse(status_code=404, content={"error": {"message": "LIF not found"}})
    rec = dict(lif)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/svm/svms
# ---------------------------------------------------------------------------

@app.get("/api/svm/svms")
def get_svms(request: Request, fields: Optional[str] = None,
             max_records: int = Query(default=20, le=1000),
             start: int = Query(default=0, ge=0)):
    records = []
    for svm in model.SVMS:
        if fields and "*" in fields:
            rec = dict(svm)
        else:
            rec = {"uuid": svm["uuid"], "name": svm["name"]}
        rec["_links"] = {"self": {"href": f"/api/svm/svms/{svm['uuid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/svm/svms/{uuid}")
def get_svm(uuid: str, request: Request):
    svm = _find_by_uuid(model.SVMS, uuid)
    if not svm:
        return JSONResponse(status_code=404, content={"error": {"message": "SVM not found"}})
    rec = dict(svm)
    rec["_links"] = _self_link(request)
    return rec


# ---------------------------------------------------------------------------
# /api/snapmirror/relationships
# ---------------------------------------------------------------------------

@app.get("/api/snapmirror/relationships")
def get_snapmirror(request: Request, fields: Optional[str] = None,
                   max_records: int = Query(default=20, le=1000),
                   start: int = Query(default=0, ge=0)):
    rels = model.snapmirror_relationships()
    records = []
    for rel in rels:
        if fields and "*" in fields:
            rec = dict(rel)
        else:
            rec = {"uuid": rel["uuid"], "source": rel["source"], "destination": rel["destination"]}
        rec["_links"] = {"self": {"href": f"/api/snapmirror/relationships/{rel['uuid']}"}}
        records.append(rec)
    return _paginate(records, request, max_records, start)


@app.get("/api/snapmirror/relationships/{uuid}")
def get_snapmirror_rel(uuid: str, request: Request):
    rels = model.snapmirror_relationships()
    rel = None
    for r in rels:
        if r["uuid"] == uuid:
            rel = r
            break
    if not rel:
        return JSONResponse(status_code=404, content={"error": {"message": "Relationship not found"}})
    rel["_links"] = _self_link(request)
    return rel


# ---------------------------------------------------------------------------
# /api/cluster/counter/tables
# ---------------------------------------------------------------------------

COUNTER_TABLES = {
    "system:node": {"name": "system:node", "description": "System counters per node"},
    "volume": {"name": "volume", "description": "Volume counters"},
    "disk:constituent": {"name": "disk:constituent", "description": "Disk counters"},
    "aggregate": {"name": "aggregate", "description": "Aggregate counters"},
    "lif": {"name": "lif", "description": "Network interface counters"},
    "wafl": {"name": "wafl", "description": "WAFL filesystem counters"},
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
def get_counter_rows(table_name: str, request: Request,
                     max_records: int = Query(default=200, le=5000),
                     start: int = Query(default=0, ge=0)):
    if table_name == "system:node":
        rows = [model.node_counters(n["name"]) for n in model.NODES]
    elif table_name == "volume":
        rows = [model.volume_counters(v) for v in model.VOLUMES]
    elif table_name == "disk:constituent":
        rows = [model.disk_counters(d) for d in model.DISKS]
    elif table_name == "aggregate":
        rows = [model.aggregate_counters(a) for a in model.AGGREGATES]
    elif table_name == "lif":
        rows = [model.lif_counters(l) for l in model.LIFS]
    elif table_name == "wafl":
        rows = [model.wafl_counters(n["name"]) for n in model.NODES]
    else:
        return JSONResponse(status_code=404, content={"error": {"message": f"Table {table_name} not found"}})

    return _paginate(rows, request, max_records, start)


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
