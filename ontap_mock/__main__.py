"""Entrypoint: start the syslog generator and the REST API server."""

import logging
import os

import uvicorn

from .syslog_gen import SyslogGenerator

logging.basicConfig(
    level=logging.DEBUG if os.environ.get("DEBUG") else logging.INFO,
    format="%(asctime)s %(name)-20s %(levelname)-8s %(message)s",
)

logger = logging.getLogger("ontap-mock")


def main():
    host = os.environ.get("API_HOST", "0.0.0.0")
    port = int(os.environ.get("API_PORT", "8443"))

    # Start syslog generator in background thread
    gen = SyslogGenerator()
    gen.start_background()
    logger.info("ONTAP mock starting: API on %s:%s", host, port)

    # Run the API server (blocks)
    uvicorn.run("ontap_mock.api:app", host=host, port=port, log_level="info")


main()
