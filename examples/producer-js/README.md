# Check a SensorFlow event in Node.js

Validate a JavaScript object before adding it to a queue or an archive. This directory runs on its own with Node.js 24 and npm. It needs network access for the initial install. The example uses synthetic measurements and sends no requests.

```sh
npm ci --ignore-scripts
npm test
node example.mjs
```

The example prints three JSON lines from a virtual pump. The first reading is 12.5 L/min. The second is missing. The third is a measured zero. Run it twice to get the same IDs, as a retry of these observations should.

To review the example's dependency inventory, run `npm sbom --package-lock-only --sbom-format cyclonedx --sbom-type application`. The version identifies the example shipped with this checkout. The npm project stays private.

## Use in a producer

From a module in this directory, pass a parsed JSON object to the [validator](validate.mjs). It returns a boolean and leaves the record unchanged.

```js
import { isSensorEvent } from "./validate.mjs";

export function encode(event) {
  if (!isSensorEvent(event)) throw new Error("Invalid sensor event");
  return JSON.stringify(event) + "\n";
}
```

Assign a UUID once per observation and retain it on retry. Pass a timestamp with a UTC offset. If a measurement is missing, send both `"value": null` and `"quality": "missing"`. Numeric zero is a reading. The validator rejects sequence numbers above JavaScript's safe integer range. Only validate JSON data from a trusted or appropriately bounded input.

Other languages can use the [standalone JSON Schema](sensor-event-v1.schema.json) with a Draft 2020-12 validator. Enable format checks for UUIDs and dates with time zones. The file describes one raw event with a required ID. It cannot check cross-event uniqueness, registered devices, units at the destination or storage policy.

The [shared cases](cases.json) are tested by both Ajv and SensorFlow. The [example](example.mjs) writes only after all three events pass. If you also have the SensorFlow CLI, save the output in a new `.jsonl` file and run `sensorflow validate --require-ids pump.jsonl` to check the entire archive.

## Replay the pump data in Python

The optional [consumer](consume.py) needs Python 3.12 and this project's `sensorflow-industrial` wheel or source installation. The `sensorflow` package on PyPI is unrelated. In a working directory where `pump.jsonl` does not already exist, run the following commands with the environment active.

```sh
node example.mjs > pump.jsonl
python -I consume.py pump.jsonl
```

The consumer registers the virtual bench in a temporary SQLite database. It replays the same three events again after reopening the database, then checks the raw history, including the missing sample and the measured zero.

```json
{"first_inserted": 3, "retry_inserted": 0, "stored": 3}
```

The example accepts only the small pump fixture (up to 16 KiB) and deletes its database on exit. Repeating the command starts a new experiment. In a real installation, duplicate detection depends on retaining event receipts.
