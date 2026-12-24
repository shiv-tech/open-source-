FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS dashboard
WORKDIR /project/apps/dashboard
COPY apps/dashboard/package*.json ./
RUN --mount=type=cache,target=/root/.npm --mount=type=secret,id=build_ca \
    if [ -r /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi && \
    npm ci --ignore-scripts --no-fund --no-audit
COPY apps/dashboard/index.html apps/dashboard/tsconfig.json apps/dashboard/vite.config.ts ./
COPY LICENSE NOTICE.md /project/
COPY apps/dashboard/scripts ./scripts
COPY apps/dashboard/src ./src
COPY apps/dashboard/public ./public
RUN npm run build && chmod -R a+rX /project/src/sensorflow/web

FROM nginxinc/nginx-unprivileged:1.30-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
COPY --from=dashboard /project/src/sensorflow/web/ /usr/share/nginx/html/
COPY --chmod=0444 infrastructure/docker/nginx.conf /etc/nginx/nginx.conf
USER 10001:10001
EXPOSE 8443
HEALTHCHECK --interval=15s --timeout=6s --start-period=15s --retries=4 \
    CMD ["curl","--noproxy","*","-fsS","--cacert","/var/local/tls/local.crt","https://127.0.0.1:8443/api/v1/readiness"]
ENTRYPOINT ["nginx","-g","daemon off;"]
