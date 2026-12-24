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
