# Run a virtual sensor

Install Python 3.12, uv and Node 24. Start in the repository root. No external account or physical device is needed.

```sh
uv sync --locked
make dashboard
uv run sensorflow demo
```

After the build finishes, you can run the demo offline. Keep the dashboard's [local assets](../reference/dashboard.md) together if you move the build.

Visit [the local dashboard](http://127.0.0.1:8765/). Open **Motor temperature**, inspect the trace, then open **Simulator** and pause or resume. **Reset** starts the signal clock again while keeping stored measurements. **Stop** turns off the generator. After a pause or stop, you may see one last update from readings that were already in the ingestion queue. The web server continues to run. Use Ctrl-C in the terminal to stop it.

The first motor run generates 60 seconds of history from the scenario. Vibration begins to rise after 65 seconds of signal time and temperature after 68 seconds. This is a deliberately synthetic example. Read the last five measurements and restart the process to verify persistence.

```sh
curl 'http://127.0.0.1:8765/api/v1/measurements?sensor_id=motor-temp&limit=5'
uv run sensorflow status --demo
```

The demo uses `.sensorflow/demo.db`. The SDK and ordinary CLI commands use `.sensorflow/sensorflow.db` by default. Run `uv run python examples/first_sensor.py` for five local samples, or `uv run python examples/async_sensors.py` to collect two independent streams. To skip the Node build, launch the demo with only uv and use its smaller built-in live monitor.

## Find a sensor outside the overview

Open **Sensor explorer**, type `motor` and select **Motor temperature**. Its page requests the sensor's own history and merges live updates. The directory shows 50 entries per page. On larger fleets use **Next**, **Previous** or search by name, ID or device. In **Devices**, open a device to limit results to its sensors. The overview and selectors show at most 5,000 entries per list. A missing recent sample in the list can mean that the sensor's reading fell outside the global window.

## Change the environment

Choose `energy`, `hvac`, `manufacturing`, `motor`, `pump` or `water` using the simulator page. To exercise a custom configuration, copy a YAML file from `src/sensorflow/simulator/scenarios` to a trusted local directory. Change a sensor ID when changing its definition. Sampling intervals are in seconds. A missing reading carries a null value. A disconnected source emits nothing. The same seed reproduces values, while distinct runs receive distinct event IDs.

```sh
uv run sensorflow simulate --file src/sensorflow/simulator/scenarios/pump.yaml --seconds 20 --seed 14
uv run sensorflow sensors list
```
