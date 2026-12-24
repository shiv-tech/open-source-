#!/bin/sh
# The broker gets its private key, the lab collector gets only its trust anchor.
set -eu
umask 077
cd /var/local/tls
if [ ! -s mqtt.crt ] || [ ! -s mqtt.key ] || ! openssl x509 -in mqtt.crt -checkend 86400 -noout; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 30 -subj /CN=mqtt \
        -addext 'subjectAltName=DNS:mqtt' -keyout mqtt.key -out mqtt.crt
fi
chmod 0750 /var/local/tls
chmod 0640 mqtt.key mqtt.crt
cp mqtt.crt /var/lib/sensorflow/mqtt.crt
