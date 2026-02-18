"""Entrypoint: start syslog generator, audit log generator, and REST API."""

import logging
import os
import subprocess
import tempfile
from pathlib import Path

import uvicorn

from .audit_gen import AuditLogGenerator
from .syslog_gen import SyslogGenerator

logging.basicConfig(
    level=logging.DEBUG if os.environ.get("DEBUG") else logging.INFO,
    format="%(asctime)s %(name)-20s %(levelname)-8s %(message)s",
)

logger = logging.getLogger("ontap-mock")

CERT_DIR = Path("/tmp/ontap-tls")


def _ensure_self_signed_cert() -> tuple[str, str]:
    """Generate a self-signed TLS cert if one doesn't exist."""
    cert = CERT_DIR / "cert.pem"
    key = CERT_DIR / "key.pem"
    if cert.exists() and key.exists():
        return str(cert), str(key)
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048",
        "-keyout", str(key), "-out", str(cert),
        "-days", "365", "-nodes",
        "-subj", "/CN=ontap-mock.lab.local/O=NetApp Mock/C=US",
    ], check=True, capture_output=True)
    logger.info("Generated self-signed TLS cert at %s", cert)
    return str(cert), str(key)


def main():
    host = os.environ.get("API_HOST", "0.0.0.0")
    port = int(os.environ.get("API_PORT", "8443"))
    use_tls = os.environ.get("API_TLS", "true").lower() in ("true", "1", "yes")

    # Start background generators
    SyslogGenerator().start_background()
    AuditLogGenerator().start_background()

    ssl_kwargs = {}
    if use_tls:
        cert, key = _ensure_self_signed_cert()
        ssl_kwargs = {"ssl_certfile": cert, "ssl_keyfile": key}
        logger.info("ONTAP mock starting: HTTPS on %s:%s (user=admin)", host, port)
    else:
        logger.info("ONTAP mock starting: HTTP on %s:%s (user=admin)", host, port)

    uvicorn.run(
        "ontap_mock.api:app",
        host=host, port=port, log_level="info",
        **ssl_kwargs,
    )


main()
