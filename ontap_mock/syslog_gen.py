"""Syslog EMS event generator.

Periodically emits realistic ONTAP EMS events via UDP syslog and records
them in the shared EMSStore so the REST API can serve them too.
"""

import logging
import math
import os
import random
import socket
import threading
import time
from datetime import datetime, timezone

from . import model
from .ems_store import ems_store

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Syslog severity mapping
# ---------------------------------------------------------------------------

ONTAP_TO_SYSLOG_SEV = {
    "emergency": 0,
    "alert": 1,
    "error": 3,
    "notice": 5,
    "informational": 6,
    "debug": 7,
}

SYSLOG_FACILITY_KERN = 0


def _prival(severity: str) -> int:
    return SYSLOG_FACILITY_KERN * 8 + ONTAP_TO_SYSLOG_SEV.get(severity, 6)


# ---------------------------------------------------------------------------
# Event templates — real ONTAP EMS events with realistic messages
# ---------------------------------------------------------------------------

# (message_name, severity, log_message_template, weight)
# weight controls relative frequency: higher = more common

ROUTINE_EVENTS = [
    (
        "kern.uptime.filer",
        "notice",
        "{time} up {days} days, {hours}:{mins} {nfs_ops} NFS ops, {cifs_ops} CIFS ops, 0 HTTP ops, 0 FCP ops, 0 iSCSI ops",
        20,
    ),
    (
        "vifmgr.portup",
        "notice",
        "A link up event was received on node {node}, port e0d.",
        5,
    ),
    (
        "vifmgr.portdown",
        "notice",
        "A link down event was received on node {node}, port e0d.",
        2,
    ),
    (
        "wafl.vol.autoSize.done",
        "notice",
        "Automatic resizing of FlexVol '{vol}' on Vserver '{svm}' was completed. New size is {new_size}.",
        3,
    ),
    (
        "mgwd.signon",
        "informational",
        "Sign on: user admin from console at {time}",
        2,
    ),
    (
        "monitor.volume.nearlyFull",
        "debug",
        "/vol/{vol} is nearly full (using or reserving {pct}% of space and {pct_inodes}% of inodes).",
        4,
    ),
    (
        "scsiblade.session.state",
        "informational",
        "FC session state change: target adapter 0a, initiator WWPN 50:0a:09:81:95:a0:be:01, session state changed to ready.",
        1,
    ),
    (
        "nfs.server.access",
        "informational",
        "NFS access to volume {vol} from client 10.0.0.{client_octet}.",
        8,
    ),
    (
        "snapmirror.status.transferComplete",
        "notice",
        "SnapMirror transfer from svm_prod:vol_data01 to svm_dr:vol_data01_mirror completed. Last transfer size: {xfer_mb} MB. Last transfer duration: {xfer_sec} seconds.",
        3,
    ),
    (
        "raid.autoPart.enabled",
        "informational",
        "Disk auto-partitioning is enabled on this system.",
        1,
    ),
]

ALERT_EVENTS = [
    (
        "callhome.battery.low",
        "alert",
        "Call home for BATTERY_LOW.",
        1,
    ),
    (
        "raid.config.disk.failed",
        "error",
        "{disk} failed.",
        2,
    ),
    (
        "raid.config.spare.disk.failed",
        "error",
        "Spare {disk} failed.",
        1,
    ),
    (
        "callhome.vol.space.crit",
        "emergency",
        "Call home for VOLUME CRITICALLY OUT OF SPACE ERROR. Volume {vol} on Vserver {svm} is at {pct}% capacity.",
        1,
    ),
    (
        "wafl.vol.full",
        "error",
        "Write to volume {vol} on Vserver {svm} failed because the volume is full.",
        1,
    ),
    (
        "cf.takeover.disabled",
        "alert",
        "takeover disabled because the local node did not receive the partner's disk inventory.",
        1,
    ),
    (
        "callhome.hainterconnect.down",
        "alert",
        "Call home for HA_INTERCONNECT_DOWN",
        1,
    ),
    (
        "callhome.spares.low",
        "alert",
        "Call home for SPARE_LOW",
        1,
    ),
    (
        "snapmirror.status.noBaseSnapshot",
        "error",
        "Can not find base snapshot for /vol/data01_mirror.",
        1,
    ),
    (
        "callhome.shlf.fan",
        "emergency",
        "Call home for SHELF COOLING UNIT FAILED",
        1,
    ),
    (
        "callhome.shlf.ps.fault",
        "error",
        "Call home for SHELF POWER SUPPLY WARNING",
        1,
    ),
    (
        "ses.status.psError",
        "alert",
        "Power supply 1 on shelf 1 on channel 0a has reported critical status.",
        1,
    ),
    (
        "monitor.shelf.fault",
        "alert",
        "Critical fault reported on disk storage shelf attached to channel 0a.",
        1,
    ),
    (
        "callhome.arw.activity.seen",
        "alert",
        "Call home for ANTI-RANSOMWARE: Ransomware activity detected on volume vol_data01 on Vserver svm_prod. A Snapshot copy was automatically created.",
        1,
    ),
    (
        "wafl.vol.runningOutOfInodes",
        "error",
        "Volume vol_logs on Vserver svm_prod is running out of inodes. Current count: 31142, limit: 31242.",
        1,
    ),
    (
        "cf.disk.inventory.mismatch",
        "error",
        "Status of the disk 0a.0.15 (present) has recently changed or the node (cluster1-02) is missing the disk.",
        1,
    ),
]


# ---------------------------------------------------------------------------
# Message formatting helpers
# ---------------------------------------------------------------------------

def _pick_node() -> str:
    return random.choice(model.NODES)["name"]


def _pick_vol() -> tuple[str, str]:
    """Return (vol_name, svm_name) for a user volume."""
    user_vols = [v for v in model.VOLUMES if not v["name"].endswith("_root")]
    vol = random.choice(user_vols)
    return vol["name"], vol["svm"]["name"]


def _format_message(template: str) -> str:
    now = datetime.now(timezone.utc)
    node = _pick_node()
    vol, svm = _pick_vol()
    days = random.randint(1, 90)
    return template.format(
        time=now.strftime("%I:%M%p").lower().lstrip("0"),
        days=days,
        hours=random.randint(0, 23),
        mins=f"{random.randint(0, 59):02d}",
        nfs_ops=random.randint(100_000, 999_999_999),
        cifs_ops=random.randint(1000, 999_999),
        node=node,
        vol=vol,
        svm=svm,
        new_size=f"{random.choice([2, 3, 4, 5, 8, 10])}GB",
        pct=random.randint(85, 99),
        pct_inodes=random.randint(1, 30),
        disk=f"0{random.choice('ab')}.0.{random.randint(0, 27)}",
        client_octet=random.randint(10, 250),
        xfer_mb=random.randint(50, 2048),
        xfer_sec=random.randint(5, 300),
    )


# ---------------------------------------------------------------------------
# Syslog formatting
# ---------------------------------------------------------------------------

def format_legacy_netapp(node: str, event_name: str, severity: str,
                         message: str) -> str:
    """Format an EMS event in legacy-netapp syslog format."""
    pri = _prival(severity)
    ts = datetime.now(timezone.utc).strftime("%b %d %H:%M:%S")
    return f"<{pri}>{ts} [{node}:{event_name}:{severity}]: {message}"


def format_rfc5424(node: str, event_name: str, severity: str,
                   message: str) -> str:
    """Format an EMS event in RFC 5424 syslog format."""
    pri = _prival(severity)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    fqdn = f"{node}.lab.local"
    return f"<{pri}>1 {ts} {fqdn} {node} - {event_name} - {message}"


# ---------------------------------------------------------------------------
# Generator loop
# ---------------------------------------------------------------------------

class SyslogGenerator:
    def __init__(self):
        self.target_host = os.environ.get("SYSLOG_TARGET_HOST", "")
        self.target_port = int(os.environ.get("SYSLOG_TARGET_PORT", "5514"))
        self.syslog_format = os.environ.get("SYSLOG_FORMAT", "legacy-netapp")
        self.routine_interval = float(os.environ.get("SYSLOG_ROUTINE_INTERVAL", "10"))
        self.alert_probability = float(os.environ.get("SYSLOG_ALERT_PROBABILITY", "0.05"))
        self._sock: socket.socket | None = None
        self._stop = threading.Event()

    def _send_udp(self, message: str):
        if not self.target_host:
            return
        try:
            if self._sock is None:
                self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._sock.sendto(
                message.encode("utf-8"),
                (self.target_host, self.target_port),
            )
        except Exception:
            logger.exception("Failed to send syslog UDP packet")

    def _emit_event(self, event_name: str, severity: str, template: str):
        node = _pick_node()
        message = _format_message(template)

        # Store in EMS ring buffer (for REST API)
        ems_store.add_event(node, event_name, severity, message)

        # Format and send syslog
        if self.syslog_format == "rfc-5424":
            line = format_rfc5424(node, event_name, severity, message)
        else:
            line = format_legacy_netapp(node, event_name, severity, message)

        self._send_udp(line)
        logger.debug("EMS: %s", line)

    def _pick_routine_event(self):
        names, sevs, templates, weights = zip(*ROUTINE_EVENTS)
        idx = random.choices(range(len(ROUTINE_EVENTS)), weights=weights, k=1)[0]
        return names[idx], sevs[idx], templates[idx]

    def _pick_alert_event(self):
        names, sevs, templates, weights = zip(*ALERT_EVENTS)
        idx = random.choices(range(len(ALERT_EVENTS)), weights=weights, k=1)[0]
        return names[idx], sevs[idx], templates[idx]

    def run(self):
        logger.info(
            "Syslog generator started: target=%s:%s format=%s interval=%ss alert_prob=%s",
            self.target_host or "(none)", self.target_port,
            self.syslog_format, self.routine_interval, self.alert_probability,
        )

        # Seed some initial history so the REST API isn't empty on first query
        for _ in range(50):
            name, sev, tmpl = self._pick_routine_event()
            self._emit_event(name, sev, tmpl)
        for _ in range(5):
            name, sev, tmpl = self._pick_alert_event()
            self._emit_event(name, sev, tmpl)

        while not self._stop.is_set():
            # Routine event
            name, sev, tmpl = self._pick_routine_event()
            self._emit_event(name, sev, tmpl)

            # Maybe an alert
            if random.random() < self.alert_probability:
                name, sev, tmpl = self._pick_alert_event()
                self._emit_event(name, sev, tmpl)

            self._stop.wait(self.routine_interval)

    def start_background(self):
        t = threading.Thread(target=self.run, daemon=True, name="syslog-gen")
        t.start()
        return t

    def stop(self):
        self._stop.set()
