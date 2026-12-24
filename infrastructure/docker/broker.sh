#!/bin/sh
set -eu
umask 077
printf 'observer:%s\nfixture:%s\n' "$MQTT_READ" "$MQTT_FIXTURE" > /tmp/users
mosquitto_passwd -U /tmp/users
# Avoid passwords in command arguments, including for the synthetic fixture.
printf '%s\n' "-u observer" "-P $MQTT_READ" > /tmp/mosquitto_sub
printf '%s\n' "-u fixture" "-P $MQTT_FIXTURE" > /tmp/mosquitto_pub
unset MQTT_FIXTURE MQTT_READ
cat > /tmp/acl <<'ACL'
user observer
topic read telemetry/lab/temperature
topic read $SYS/broker/uptime
user fixture
topic write telemetry/lab/temperature
ACL
cat > /tmp/broker.conf <<'CONFIG'
listener 8883
certfile /tls/mqtt.crt
keyfile /tls/mqtt.key
allow_anonymous false
password_file /tmp/users
acl_file /tmp/acl
persistence true
persistence_location /mosquitto/data/
sys_interval 2
message_size_limit 65536
max_queued_messages 256
connection_messages false
log_dest stdout
CONFIG
exec mosquitto -c /tmp/broker.conf
