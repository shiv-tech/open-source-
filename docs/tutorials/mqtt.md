# Connect an MQTT simulator

Use three terminals in the repository root. Run `uv sync --locked --extra protocols` once. The following anonymous broker is a disposable lab fixture exposed only on loopback. Keep port 1883 free.

```sh
docker run --rm -p 127.0.0.1:1883:1883 eclipse-mosquitto:2.0.22 mosquitto -c /mosquitto-no-auth.conf
```

In terminal two, subscribe to the explicit topic in `configs/mqtt.yaml`. Start the generator promptly in terminal three.

```sh
uv run --no-sync sensorflow collect configs/mqtt.yaml --count 5
```

```sh
uv run --no-sync python examples/mqtt_fixture.py
```

The fixture publishes only synthetic observations to the loopback broker. The adapter subscribes only. Expect five new readings when the broker and source are connected. Check `uv run sensorflow status` before and after. Stop both the generator and the broker with Ctrl-C. For the automated equivalent, use `uv run --all-extras --group integration pytest --infrastructure -k mosquitto`.
