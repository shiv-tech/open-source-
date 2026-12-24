#!/bin/sh
# Compose-only local TLS bootstrap. The Kubernetes profile terminates TLS upstream.
set -eu
umask 077
cd /var/local/tls
if [ ! -s local.crt ] || [ ! -s local.key ] || ! openssl x509 -in local.crt -checkend 86400 -noout; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 30 -subj /CN=localhost \
        -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' -keyout local.key -out local.crt
fi
cd "$SENSORFLOW_HOME"
exec sensorflow serve --host 0.0.0.0 --port 8765
