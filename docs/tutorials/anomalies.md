# Detect a virtual motor fault

Launch `uv run sensorflow demo` in a clean directory after installation. The initial motor scenario generates a minute of normal synthetic history. The generator then adds a gradual vibration increase after 65 seconds of signal time and a temperature increase after 68 seconds. Check the simulator clock, since pause stops signal time and reset returns it to zero.

```sh
curl 'http://127.0.0.1:8765/api/v1/anomalies?sensor_id=motor-vib&limit=3'
curl 'http://127.0.0.1:8765/api/v1/alerts?status=open'
```

The motor YAML includes illustrative advisory limits of 4.5 mm/s and 75 °C on the raw simulated channels. They are teaching values. They have no authority for any real asset. Expect a positive anomaly after the vibration limit is exceeded and an alert after two consecutive matches. The temperature channel follows later. The detector never issues equipment commands.

Open **Anomalies** and select **Bearing vibration**. In this run the first two readings over the limit were 4.567 and 4.916 mm/s. The table rounds the displayed value, while the explanation preserves the raw comparison. The score of 1 means that the limit was crossed. It gives no estimate of failure probability.

![A simulated motor crossing the vibration limit twice](../assets/anomalies.png)

Other sources use a rolling modified z-score in automatic mode. To experiment with an alternative, read the current pipelines and submit a sensor-specific configuration with the latest revision. For example, a new configuration for `pump-flow` can use the following JSON.

```json
{"sensor_id":"pump-flow","detector":{"method":"iqr","window":60,"threshold":1.5}}
```

Only earlier good observations enter the baseline. Warmup needs at least eight samples. Out-of-order observations do not rewrite an already used baseline. See [analytics and validation](../reference/analytics.md).
