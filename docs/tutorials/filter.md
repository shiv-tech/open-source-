# Apply a signal filter

Run this example from the repository root with `uv run python examples/filter_signal.py`. The isolated spike is removed by the median filter. Moving averages reduce high-frequency noise with a delay.

```python
from sensorflow.processing.signal import median_filter, moving_average

raw = [10, 10, 32, 10, 10]
clean = median_filter(raw, 3)
print(clean)
print(moving_average(raw, 3))
```

With a running demo, compare originals and filtered values from the API.

```sh
curl 'http://127.0.0.1:8765/api/v1/signals/motor-temp?method=mean&window=5&limit=60'
```

Read `samples`, `filtered`, `frequency_hz` and `amplitude`. A 422 response after reset may indicate too few regularly sampled observations. Wait for another five consecutive samples. See [instrumentation](../reference/instrumentation.md) for the sampling rules. For a persisted transformation, follow the [pipeline tutorial](pipeline.md).
