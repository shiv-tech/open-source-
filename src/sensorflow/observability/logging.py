"""JSON logs with a deliberately small allowlist of structured fields."""

import json
import logging
import re
from datetime import UTC, datetime

# On the first credential indicator, discard the rest of that line. This also
# covers quoted values containing spaces, URL credentials and bearer material.
_SECRET = re.compile(
    r"""(?is)(bearer\s+|(?:password|token|secret|api[_-]?key|authorization|cookie)["']?\s*[:=]\s*|//[^/:@\s]+:).*"""
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        values = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _SECRET.sub(r"\1[redacted]", record.getMessage()),
        }
        for key in ("request_id", "event_id", "sensor_id", "status", "duration_ms", "reason"):
            if hasattr(record, key):
                value = getattr(record, key)
                values[key] = (
                    _SECRET.sub(r"\1[redacted]", value) if isinstance(value, str) else value
                )
        if record.exc_info and record.exc_info[0]:
            values["exception"] = record.exc_info[0].__name__
        return json.dumps(values, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("sensorflow")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
