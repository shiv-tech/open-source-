# Read a simulated Modbus input

Start the mock server on the local machine.

```sh
uv sync --locked --extra protocols
uv run --no-sync python examples/modbus_fixture.py
```

In another terminal, read input register 12 on the loopback endpoint configured in `configs/modbus.yaml`.

```sh
uv run --no-sync sensorflow collect configs/modbus.yaml --count 3
uv run --no-sync sensorflow sensors list
```

Expect a sensor named `mb-temp`. The fixture serves only unit 1, function 04, address 12, quantity 1. Its raw value 247 multiplied by 0.1 represents 24.7 C. Original register values are retained in event metadata. Stop the mock server with Ctrl-C. For RTU framing, the POSIX test creates a virtual serial pair and checks the request bytes without any hardware.

## Pressure transmitter bench

Use a checkout with the protocols extra and run the following from the project root. This command starts its own loopback fixture on a temporary port. There is no hardware address to supply.

```sh
uv run --no-sync python examples/industrial_bench.py
```

A simulated input card represents a 4–20 mA transmitter with a 0–10 bar span. Register 12 contains unsigned microamps. SensorFlow computes `bar = (microamps − 4000) / 1600` and preserves the register value in event metadata. The transmitter advances one step per valid request. A deliberately dropped connection after the third step produces one `source unavailable` warning on stderr. The JSON result on stdout should show one failed read and one reconnect.

| Input (mA) | Pressure (bar) | Expected advisory state |
| --- | --- | --- |
| 4, 12, 16.8 | 0, 5, 8 | At or below the high threshold |
| 18.4, 20 | 9, 10 | Two consecutive values above 8 open the episode |
| 16.4 | 7.75 | Still open within the 0.5 bar hysteresis band |
| 15.6, 4 | 7.25, 0 | Resolved |

The bench closes and reopens the database before it reads the eight stored samples, retries their original IDs and delivers the open and resolve notifications to a mock. Expect eight duplicates, two mock deliveries and zero pending or held journal events. The temporary directory is removed on exit. This is a stepped protocol simulation. It does not validate a physical current loop, sampling accuracy, transmitter diagnostics or industrial safety functions.

For the full [adapter checks](../development/testing.md#isolated-labs), use `make install-all hardware-lab` on a Linux host with a disposable Docker daemon. The additional checks include a pseudo-terminal RTU exchange, a fixed OPC UA node, synthetic MQTT, serial, HTTP and WebSocket input.
