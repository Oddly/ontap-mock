FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir .  2>/dev/null || pip install --no-cache-dir fastapi 'uvicorn[standard]'

COPY ontap_mock/ ontap_mock/

EXPOSE 8443
# UDP syslog is outbound only — no port to expose

ENV API_HOST=0.0.0.0
ENV API_PORT=8443
ENV SYSLOG_TARGET_HOST=""
ENV SYSLOG_TARGET_PORT=5514
ENV SYSLOG_FORMAT=legacy-netapp
ENV SYSLOG_ROUTINE_INTERVAL=10
ENV SYSLOG_ALERT_PROBABILITY=0.05

CMD ["python", "-m", "ontap_mock"]
