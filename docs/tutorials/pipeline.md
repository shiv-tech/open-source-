# Configure a processing pipeline

Start the demo and check the original motor temperature. The sensor registration unit remains °C. Edit its derived stream by submitting a typed pipeline.

```sh
curl -s 'http://127.0.0.1:8765/api/v1/measurements?sensor_id=motor-temp&limit=1'
curl -s -H 'Content-Type: application/json' -d '{"sensor_id":"motor-temp","target_unit":"K","smoothing":"mean","window":5}' http://127.0.0.1:8765/api/v1/pipelines
curl -s http://127.0.0.1:8765/api/v1/pipelines
```

After several ticks, repeat the first GET. The result retains the source value in `raw.value`. The processed value is a rolling mean in kelvin. Inspect `lineage` and `pipeline`. Each change starts a fresh window. Include the latest `revision` in the next POST to prevent lost edits. To return to the original units, send the current revision and sensor ID with no optional transforms.

The persisted snapshot keeps the values needed by the configured detector and smoother. The default detector uses the last 60 valid prior observations. Mean and median retain their configured input window. EMA uses the previous filtered value. Changing the pipeline revision resets the baseline. A late sample leaves it unchanged.

## Export and replay

```sh
uv run sensorflow export --demo --sensor-id motor-temp --output temperatures.csv
uv run sensorflow export --demo --format json --output history.json --limit 500
uv run sensorflow validate history.json --require-ids
```

Read the [validation summary](../reference/cli.md#validate-an-archive) before replay. The exported file should contain explicit IDs, so `generated_ids` should be zero. If you only want to test a producer, stop after validation. The replay command below targets demo storage.

```sh
uv run sensorflow replay --demo history.json
uv run --extra parquet sensorflow export --demo --format parquet --output history.parquet
```

CSV and JSON support `--compress` for gzip. Parquet uses Zstandard. Files are created exclusively. CSV includes a lossless JSON copy of the raw event and guards cells that look like spreadsheet formulas. Use raw event IDs for replay. Replaying the same JSON into the same retained history should add zero records. Time filters accept aware ISO 8601 timestamps with an inclusive start and exclusive end. The export limit defaults to 100,000 rows, oldest first. Split larger archives by time. The HTTP replay endpoint takes raw UTF-8 CSV, JSON or JSON Lines bytes, up to 4 MiB and 5,000 registered events. Local replay accepts up to 32 MiB. Do not replay archives from unknown origins.
