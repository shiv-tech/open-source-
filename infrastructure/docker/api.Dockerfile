FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS build
COPY --from=uv /uv /bin/uv
WORKDIR /build
ENV UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/sensorflow UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md LICENSE NOTICE.md ./
COPY src ./src
ARG WITH_ANALYTICS=false
RUN --mount=type=cache,target=/root/.cache/uv --mount=type=secret,id=build_ca \
    if [ -r /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi && \
    if [ "$WITH_ANALYTICS" = true ]; then set -- --extra ml --extra parquet; else set --; fi && \
    uv sync --locked --no-dev --no-editable --python /usr/local/bin/python \
    --extra postgres --extra protocols --extra distributed --extra tracing "$@" && \
    /opt/sensorflow/bin/sensorflow version

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS runtime
ENV PATH="/opt/sensorflow/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SENSORFLOW_HOME=/var/lib/sensorflow
RUN groupadd --gid 10001 sensorflow && useradd --uid 10001 --gid 10001 --home-dir /var/lib/sensorflow --no-create-home sensorflow && \
    install -d -o 10001 -g 10001 -m 700 /var/lib/sensorflow /var/local/tls
COPY --from=build /opt/sensorflow /opt/sensorflow
COPY --chmod=0555 infrastructure/docker/local-start.sh /usr/local/bin/local-start
USER 10001:10001
WORKDIR /var/lib/sensorflow
EXPOSE 8765
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=4 \
    CMD ["python","-c","import urllib.request as u; u.urlopen('http://127.0.0.1:8765/api/v1/readiness',timeout=3)"]
CMD ["sensorflow","serve","--host","0.0.0.0","--port","8765"]
