# Read-only sources

Use a workstation on an isolated test network. Configure one authorized sensor per source. `sensorflow collect` reads a trusted local file and writes to the normal local database. The API does not accept target URLs. Never grant the monitoring identity write privileges. No component discovers endpoints or writes to a device.

```sh
uv sync --locked --extra protocols
uv run --no-sync sensorflow collect configs/modbus.yaml --count 3
```

The YAML contract is `sensorflow.protocols.SourceConfig`. Use the complete matching device and sensor definitions in [the Modbus tutorial](../tutorials/modbus.md) or [the MQTT tutorial](../tutorials/mqtt.md). Each additional configuration below specifies the fields that change for a different driver.

| Protocol | Example endpoint | Required or useful fields | Behavior |
| --- | --- | --- | --- |
| `mqtt` | `mqtt://127.0.0.1:1883` | `topic: sensorflow/lab/temperature` | One exact subscription, QoS 1. For TLS use `mqtts://`, a username and an injected `SENSORFLOW_SOURCE_PASSWORD` |
| `modbus_tcp` | `tcp://127.0.0.1:15020` | `input_register: 12`, `unit_id: 1`, `scale: 0.1` | Function 04, one unsigned 16-bit input register. Address is zero-based |
| `modbus_rtu` | `/dev/pts/9` | `input_register: 12`, `baudrate: 9600` | Same request over a specified serial port, 8N1 |
| `serial` | `/dev/pts/9` | `baudrate: 9600` | Receive newline-delimited JSON |
| `opcua` | `opc.tcp://127.0.0.1:4840/bench/` | `node_id: "ns=2;s=Temperature"` | Read one numeric node. Anonymous lab endpoint only |
| `http` | `http://127.0.0.1:9009/reading` | Sensor interval | GET, no redirect following. HTTP push uses POST /api/v1/measurements |
| `websocket` | `ws://127.0.0.1:9009/stream` | Sensor and device mapping | Receive frames. No application messages sent |
| CSV and JSON | Local file path | `Replay(path, speed=0)` | Up to 32 MiB. Use event objects or exported readings. JSON Lines is supported |
| Simulator | Built-in scenario | `Simulation(load_scenario("motor"))` | Generates seeded events in process |

Use a virtual serial endpoint created by the integration test. The example path does not identify a real device. The read-only OPC UA lab client has no certificate enrollment or production security policy selection. Use encrypted channels and verify server identities in networked deployments. Do not place credentials in endpoint URLs or YAML. Do not connect plaintext lab drivers to untrusted networks.

## Frame and retry contract

For HTTP, MQTT, WebSocket and serial, send a JSON number or an object such as `{"value": 24.7, "sequence_number": 7}`. Include a stable UUID `event_id` and timezone-aware `timestamp` for redelivery. Local metadata fills omitted fields. A device or unit mismatch is rejected. Without supplied IDs repeated frames count as separate observations. Optional non-identity scaling records the original number, scale and offset in metadata. Incoming messages have a 64 KiB bound. Polling clients wait one sampling interval between responses.

For a complete read path with an injected disconnect, run the [pressure transmitter bench](../tutorials/modbus.md#pressure-transmitter-bench). Its simulated device can only create mock notification rules.

Each source owns a connection. A second iterator on an active reader is rejected. Close the current one before reuse. Its `health` records accepted frames, validation failures, cleanup failures (`close_failures`), last message time, retry count and error class. Connection attempts and reads use the configured timeout. Choose it longer than the largest expected gap. Transport failures close the handle and retry with bounded exponential backoff and jitter, capped at 60 s. Set `max_retries: 0` to fail immediately. Malformed frames increment a counter and do not reach storage. A local MQTT client buffer can overflow. Broker QoS alone cannot ensure end-to-end delivery. Use an upstream durable source for loss-sensitive work.

## Local replay

Use [`sensorflow validate`](cli.md#validate-an-archive) to check a nonempty file without a database. `read_events(path)` validates each record as consumed. Callers that stop early should close the generator. The CLI and `Replay(path).events()` finish validating a private snapshot before emitting any readings. This preserves source order, generated defaults and UUIDs even if the input is replaced. The UTF-8 input limit is 32 MiB. Records in a top-level JSON array are decoded individually. The HTTP endpoint has separate limits of 4 MiB and 5,000 records.

The snapshot holds up to 1 MiB in memory before spilling to the operating system's temporary directory. Decoding an individual large object and serializing a batch can require more memory. Reserve local scratch space for the normalized records, which can exceed the input size. Use a trusted, access-controlled temporary directory. A staging failure happens before the first batch. Failures after validation can leave earlier SQL groups committed. Retry with the original IDs.

For an async consumer, use `contextlib.aclosing(reader.events())` to release the connection on cancellation or early exit. Exercise loopback and pseudo-terminal fixtures with `uv run --all-extras --group integration pytest tests/integration/test_adapters.py --infrastructure`. No physical compatibility or field reliability is inferred from those tests.
