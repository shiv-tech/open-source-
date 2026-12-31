import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import schema from "./sensor-event-v1.schema.json" with { type: "json" };

const ajv = new Ajv2020({ strict: true, ownProperties: true });
addFormats(ajv, ["uuid", "date-time"]);
const matches = ajv.compile(schema);

// Compile once. Reject sequence numbers that JavaScript may already have rounded.
export function isSensorEvent(event) {
  return (
    matches(event) &&
    (!Object.hasOwn(event, "sequence_number") ||
      Number.isSafeInteger(event.sequence_number))
  );
}
