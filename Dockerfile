FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir .  2>/dev/null || pip install --no-cache-dir fastapi 'uvicorn[standard]'

COPY ontap_mock/ ontap_mock/

EXPOSE 8443

ENV API_HOST=0.0.0.0
ENV API_PORT=8443
ENV API_TLS=true
ENV API_USER=admin
ENV API_PASS=netapp123
ENV SYSLOG_TARGET_HOST=""
ENV SYSLOG_TARGET_PORT=5514
ENV SYSLOG_FORMAT=legacy-netapp
ENV SYSLOG_ROUTINE_INTERVAL=10
ENV SYSLOG_ALERT_PROBABILITY=0.05
ENV AUDIT_LOG_DIR=/data/audit
ENV AUDIT_LOG_INTERVAL=15
ENV AUDIT_EVENTS_PER_CYCLE=5

CMD ["python", "-m", "ontap_mock"]
