# Sensor event contract

`sensorflow.domain.SensorEvent` defines the input contract. The API and database associate an organization with the authenticated request. An event cannot select another tenant. Unknown top-level fields and schema versions fail validation. The serialized model uses snake case.

```json
{
  "event_id": "2b3764fc-4999-4d89-84d6-3d43879783ef",
  "schema_version": 1,
  "device_id": "bench",
  "sensor_id": "demo-t",
  "sensor_type": "temperature",
  "timestamp": "2026-01-01T12:00:00Z",
  "received_at": "2026-01-01T12:00:00.080Z",
  "sequence_number": 25,
  "value": 19.5,
  "unit": "C",
  "quality": "good",
  "location": "Virtual bench",
  "metadata": {"simulated": true, "channel": 1},
  "source_protocol": "simulator",
  "calibration_version": "raw"
}
```

This is an illustrative synthetic event. Use a new UUID for a different observation. Reuse the original UUID when retrying the same observation.

| Fields | Contract |
| --- | --- |
| `event_id`, `schema_version` | UUID, generated if omitted except the Kafka endpoint which requires it explicitly. Version 1 only. |
| `device_id`, `sensor_id`, `sensor_type` | Match the registered device and sensor. IDs start with an ASCII letter or digit, then letters, digits, underscores, dots or dashes up to 64 characters total. |
| `timestamp`, `received_at` | Aware times converted to UTC. Timestamp is acquisition time. Receive time defaults to the service clock. HTTP submissions replace arrival time and source. Archive replay preserves original event fields. |
| `sequence_number` | Optional integer between zero and 2⁶³−1 inclusive. Defaults to zero. Gaps can be meaningful only if a producer increments its sequence. |
| `value`, `unit` | Finite JSON number or explicit missing value. Numeric strings, booleans, NaN and infinities are rejected. Trimmed nonempty unit up to 24 characters. |
| `quality` | `good` by default. `uncertain`, `bad` and `stale` require a numeric reading. `missing` requires null. |
| `location`, `metadata` | Nonempty label up to 128 characters and up to 32 keyed scalar attributes. Strings are limited to 512 characters. Nested objects and arrays are rejected. |
| `source_protocol`, `calibration_version` | Source and calibration identifiers default to `sdk` and `raw`. Keep provenance separate from the processing revision. |

Built-in type names include `temperature`, `pressure`, `humidity`, `vibration`, `flow_rate`, `liquid_level`, `voltage`, `current`, `power`, `energy_consumption`, `rotational_speed`, `proximity`, `position`, `gas_concentration` and `custom`. An application can use a more specific identifier such as `dew_point`. A type name does not assign an engineering unit or define physical limits. The registry supplies the unit and interval.

## Standalone producer schema

Run `sensorflow schema` to print the Draft 2020-12 JSON Schema for **one raw event with a supplied ID**. The same file ships as `examples/producer-js/sensor-event-v1.schema.json` in the source distribution. All references resolve within that file. Enable `uuid` and `date-time` format checks in your validator. The [JavaScript example](../tutorials/producer-ci.md#produce-events-with-javascript) uses Ajv with those checks enabled.

Send a JSON number for a measurement, including a measured zero. Send `null` only with explicit `"quality": "missing"`. Omitting quality implies a good reading. Send already trimmed units and location labels. For interoperability, send ISO timestamps such as `2026-01-01T12:00:00Z` or `2026-01-01T17:30:00+05:30`, canonical UUID strings and integer sequence numbers. Include seconds and the full offset. Year zero and leap seconds are unsupported. JavaScript producers should stay within the safe integer range or use a lossless encoding tool.

The profile requires an ID so a retry can keep the same identity. Ordinary replay and HTTP ingestion still accept an omitted ID where documented above. Schema validation cannot check other records, retries, sensor registration or destination policy. JSON parsers also differ in numeric precision and how they handle integer-valued decimals. Run `sensorflow validate --require-ids` on a representative archive as a final check against the Python parser.

## Processing and schema changes

The resulting `Reading` carries `raw`, processed `value` and `unit`, `late`, `pipeline`, `lineage`, `anomaly_score` and `explanation`. Keep the source measurement when a filter changes the derived value. A forward fill can supply a processed estimate while the raw quality remains missing. Good, ordered observations update statistical windows. A repeated UUID cannot replace existing history. Event-time watermarks and the configured policy determine how a delayed observation is handled. See [ingestion and replay](../architecture/data-flow.md).

Introduce a new schema with an explicit translator and round-trip tests. Define the units, identity policy, field defaults and compatibility horizon. Preserve original event IDs for equivalent observations. Stage compatible readers first and replay a reviewed fixture before accepting new producers. The current consumer deliberately rejects unknown versions.
