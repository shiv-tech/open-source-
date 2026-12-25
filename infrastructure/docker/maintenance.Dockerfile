# Optional, one-shot upgrade tool. Match the client to the Compose database release.
FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325
ENV PATH="/opt/sensorflow/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SENSORFLOW_HOME=/var/lib/sensorflow SENSORFLOW_AUTO_MIGRATE=false
RUN --mount=type=bind,source=.,target=/build,readonly \
    --mount=type=bind,from=uv,source=/uv,target=/bin/uv,readonly \
    --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=build_ca \
    set -eu; cd /build; \
    if [ -r /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi; \
    UV_PYTHON_INSTALL_DIR=/opt/python UV_PROJECT_ENVIRONMENT=/opt/sensorflow UV_LINK_MODE=copy \
        uv sync --locked --no-dev --no-editable --managed-python --python 3.12.16 --extra postgres; \
    pg_dump --version; pg_restore --version; sensorflow version; \
    mkdir -p /var/lib/sensorflow /var/lib/collector /backups; \
    chown 10001:10001 /var/lib/sensorflow /var/lib/collector /backups; \
    chmod 700 /var/lib/sensorflow /var/lib/collector /backups
USER 10001:10001
WORKDIR /var/lib/sensorflow
ENTRYPOINT ["sensorflow", "migrate"]
CMD []
