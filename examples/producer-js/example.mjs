import { isSensorEvent } from "./validate.mjs";

// Each synthetic sample has an ID assigned at acquisition. Retries reuse it.
const samples = [
  ["86d804e2-1dce-41d9-aac7-72abff2db8f2", "2026-01-01T12:00:00Z", 12.5],
  ["a5291681-8f9e-401d-a77e-6bfa02082efc", "2026-01-01T12:00:01Z", null],
  ["658f8220-4749-4c26-86c4-a1247e85b65b", "2026-01-01T12:00:02Z", 0],
];
const events = samples.map(([event_id, timestamp, value], index) => ({
  event_id,
  timestamp,
  device_id: "bench",
  sensor_id: "pump-flow",
  sensor_type: "flow_rate",
  unit: "L/min",
  sequence_number: index,
  value,
  quality: value === null ? "missing" : "good",
  source_protocol: "simulator",
  metadata: { simulated: true },
}));

if (!events.every(isSensorEvent)) {
  throw new Error("Invalid pump data. No events emitted.");
}
for (const event of events) console.log(JSON.stringify(event));
