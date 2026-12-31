"""Portable contract for one v1 event from an independent producer."""

import json

from sensorflow.domain import METADATA_TEXT_LIMIT, SensorEvent


def producer_schema() -> str:
    """Render a self-contained JSON Schema without changing the API's input model."""
    spec = SensorEvent.model_json_schema(mode="validation")
    spec["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    spec["title"] = "SensorFlow v1 event with a producer-supplied ID"
    spec["required"].append("event_id")

    # Pydantic's field and model validators are not exported automatically.
    definitions = spec["$defs"]
    for option in definitions["MetadataValue"]["anyOf"]:
        if option["type"] == "string":
            option["maxLength"] = METADATA_TEXT_LIMIT
    for field in ("Label", "Unit"):
        definitions[field]["pattern"] = r"\S"

    # Date-time validators may allow leap seconds, year zero or a bare hour offset.
    # Keep the format check for calendar validity and constrain the wire syntax here.
    for name in ("timestamp", "received_at"):
        timestamp = spec["properties"][name]
        timestamp["pattern"] = (
            r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-5][0-9]"
            r"(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})$"
        )
        timestamp["not"] = {"pattern": "^0000-"}

    # An absent quality defaults to good, which requires a number.
    spec["if"] = {"required": ["quality"], "properties": {"quality": {"const": "missing"}}}
    spec["then"] = {"properties": {"value": {"type": "null"}}}
    spec["else"] = {"properties": {"value": {"type": "number"}}}
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False)
