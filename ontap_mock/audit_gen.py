"""Audit log generator — CIFS/NFS file-access events in XML format.

ONTAP writes audit logs to a staging volume on the SVM. This generator
creates XML files in a directory that can be volume-mounted and read by
Filebeat.

The format matches ONTAP's XML audit log output (similar to Windows EVTX
but in XML), with fields for event ID, user, client IP, file path, and
the operation performed.
"""

import logging
import os
import random
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Audit event templates
# ---------------------------------------------------------------------------

# ONTAP CIFS audit event IDs match Windows Security Event Log conventions
# See: https://docs.netapp.com/us-en/ontap/nas-audit/auditing-events-concept.html
AUDIT_EVENTS = [
    # (event_id, operation, description, weight)
    (4663, "ReadData", "An attempt was made to access an object", 30),
    (4663, "WriteData", "An attempt was made to access an object", 20),
    (4656, "Open", "A handle to an object was requested", 25),
    (4658, "Close", "The handle to an object was closed", 25),
    (4670, "SetAttr", "Permissions on an object were changed", 3),
    (4659, "Delete", "A handle to an object was requested with intent to delete", 2),
    (4660, "Delete", "An object was deleted", 2),
    (4664, "HardLink", "An attempt was made to create a hard link", 1),
    (4656, "Rename", "A handle to an object was requested", 3),
    (5140, "Share", "A network share object was accessed", 10),
    (5145, "Share", "A network share object was checked to see whether client can be granted desired access", 8),
]

USERS = [
    ("LABDOM\\jsmith", "S-1-5-21-3623811015-3361044348-30300820-1013"),
    ("LABDOM\\admin", "S-1-5-21-3623811015-3361044348-30300820-500"),
    ("LABDOM\\svc_backup", "S-1-5-21-3623811015-3361044348-30300820-1022"),
    ("LABDOM\\analyst1", "S-1-5-21-3623811015-3361044348-30300820-1031"),
    ("LABDOM\\dba_user", "S-1-5-21-3623811015-3361044348-30300820-1045"),
    ("root", "0"),
]

CLIENT_IPS = [
    "10.0.1.50", "10.0.1.51", "10.0.1.52", "10.0.1.100",
    "10.0.2.20", "10.0.2.21", "10.0.2.30",
]

FILE_PATHS = [
    "\\data01\\reports\\quarterly_2026_Q1.xlsx",
    "\\data01\\reports\\sales_summary.docx",
    "\\data01\\shared\\team_notes.txt",
    "\\data01\\projects\\webapp\\config.json",
    "\\data01\\projects\\webapp\\deploy.sh",
    "\\data01\\finance\\budget_2026.xlsx",
    "\\data01\\finance\\invoices\\INV-20260218.pdf",
    "\\data01\\hr\\policies\\remote_work.docx",
    "\\cifs_share\\public\\readme.txt",
    "\\cifs_share\\marketing\\campaign_assets\\logo.png",
    "\\cifs_share\\marketing\\campaign_assets\\banner.psd",
    "\\cifs_share\\engineering\\designs\\architecture.vsdx",
    "\\cifs_share\\engineering\\src\\main.py",
    "\\logs\\app.log",
    "\\logs\\audit.log",
    "\\logs\\error.log",
]

SHARE_NAMES = ["data01", "cifs_share", "logs", "public"]


def _generate_audit_xml(event_id: int, operation: str, description: str) -> str:
    """Generate a single audit event in ONTAP XML format."""
    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    user, sid = random.choice(USERS)
    client_ip = random.choice(CLIENT_IPS)
    file_path = random.choice(FILE_PATHS)
    share_name = random.choice(SHARE_NAMES)
    handle_id = f"0x{random.randint(0x100, 0xFFFF):x}"
    result = random.choices(["Success", "Failure"], weights=[95, 5], k=1)[0]
    status_code = "0x0" if result == "Success" else "0xC0000022"

    return f"""<Event>
  <System>
    <Provider Name="NetApp-Security-Auditing" />
    <EventID>{event_id}</EventID>
    <EventName>{operation}</EventName>
    <Version>1</Version>
    <Source>CIFS</Source>
    <Level>0</Level>
    <Opcode>0</Opcode>
    <Keywords>{result}</Keywords>
    <Result>{result}</Result>
    <TimeCreated SystemTime="{ts}" />
    <Correlation />
    <Channel>Security</Channel>
    <Computer>svm_prod</Computer>
  </System>
  <EventData>
    <Data Name="SubjectIP" >{client_ip}</Data>
    <Data Name="SubjectPort" >445</Data>
    <Data Name="SubjectUnix" >{sid}</Data>
    <Data Name="SubjectUserSid" >{sid}</Data>
    <Data Name="SubjectUserName" >{escape(user)}</Data>
    <Data Name="SubjectDomainName" >LABDOM</Data>
    <Data Name="ObjectServer" >Security</Data>
    <Data Name="ObjectType" >File</Data>
    <Data Name="HandleID" >{handle_id}</Data>
    <Data Name="ObjectName" >{escape(file_path)}</Data>
    <Data Name="ShareName" >{escape(share_name)}</Data>
    <Data Name="AccessMask" >{operation}</Data>
    <Data Name="DesiredAccess" >{operation}</Data>
    <Data Name="Attributes" >Normal</Data>
    <Data Name="StatusCode" >{status_code}</Data>
    <Data Name="Description" >{escape(description)}</Data>
  </EventData>
</Event>"""


class AuditLogGenerator:
    def __init__(self):
        self.output_dir = Path(os.environ.get("AUDIT_LOG_DIR", "/data/audit"))
        self.interval = float(os.environ.get("AUDIT_LOG_INTERVAL", "15"))
        self.events_per_cycle = int(os.environ.get("AUDIT_EVENTS_PER_CYCLE", "5"))
        self.max_file_events = int(os.environ.get("AUDIT_MAX_FILE_EVENTS", "500"))
        self._stop = threading.Event()
        self._current_file_events = 0
        self._file_counter = 0

    def _rotate_file(self) -> Path:
        self._file_counter += 1
        ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        return self.output_dir / f"audit_svm_prod_{ts}_{self._file_counter:04d}.xml"

    def run(self):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Audit log generator started: dir=%s interval=%ss events/cycle=%d",
                     self.output_dir, self.interval, self.events_per_cycle)

        current_file = self._rotate_file()
        # Write XML header
        current_file.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<Events>\n')
        self._current_file_events = 0

        while not self._stop.is_set():
            events_xml = []
            for _ in range(self.events_per_cycle):
                ev_tuple = random.choices(
                    AUDIT_EVENTS,
                    weights=[e[3] for e in AUDIT_EVENTS],
                    k=1,
                )[0]
                events_xml.append(_generate_audit_xml(ev_tuple[0], ev_tuple[1], ev_tuple[2]))

            with open(current_file, "a") as f:
                for xml in events_xml:
                    f.write(xml + "\n")

            self._current_file_events += len(events_xml)

            # Rotate when file gets large
            if self._current_file_events >= self.max_file_events:
                with open(current_file, "a") as f:
                    f.write("</Events>\n")
                current_file = self._rotate_file()
                current_file.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<Events>\n')
                self._current_file_events = 0

            self._stop.wait(self.interval)

    def start_background(self):
        t = threading.Thread(target=self.run, daemon=True, name="audit-gen")
        t.start()
        return t

    def stop(self):
        self._stop.set()
