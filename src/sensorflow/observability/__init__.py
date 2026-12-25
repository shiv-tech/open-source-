"""Low-cardinality process instrumentation and tenant-scoped recent statistics."""

import time
from collections import defaultdict, deque
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from importlib import import_module
from typing import TYPE_CHECKING, Any

import psutil
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from sensorflow.core import Settings

if TYPE_CHECKING:
    from sensorflow.ingestion.journal import JournalBacklog
    from sensorflow.storage.backlog import AdvisoryBacklog


@dataclass
class Recent:
    start: float = field(default_factory=time.monotonic)
    throughput: deque[tuple[int, int]] = field(default_factory=lambda: deque(maxlen=100))
    latency: deque[float] = field(default_factory=lambda: deque(maxlen=512))
    inserted: int = 0
    duplicates: int = 0
    dropped: int = 0
    rejected: int = 0
    recovered: int = 0
    reconnects: int = 0

    def received(self, count: int) -> None:
        """Aggregate into 100 ms bins instead of evicting samples during bursts."""
        tick = int(time.monotonic() * 10)
        if self.throughput and self.throughput[-1][0] == tick:
            count += self.throughput.pop()[1]
        self.throughput.append((tick, count))

    def rate(self) -> float:
        now = time.monotonic()
        age = max(1.0, min(now - self.start, 10.0))
        cutoff = int(now * 10) - 100
        return round(sum(n for tick, n in self.throughput if tick > cutoff) / age, 2)


class Telemetry:
    def __init__(self, settings: Settings) -> None:
        self.registry = CollectorRegistry()
        self.process = psutil.Process()
        self.recent: dict[str, Recent] = defaultdict(Recent)
        self.provider: Any = None
        self.tracer: Any = None

        def counter(name: str, description: str) -> Counter:
            return Counter("sensorflow_" + name, description, registry=self.registry)

        def gauge(name: str, description: str) -> Gauge:
            return Gauge("sensorflow_" + name, description, registry=self.registry)

        def histogram(name: str, description: str) -> Histogram:
            return Histogram(
                "sensorflow_" + name,
                description,
                registry=self.registry,
                buckets=(
                    0.0001,
                    0.0005,
                    0.001,
                    0.002,
                    0.005,
                    0.01,
                    0.025,
                    0.05,
                    0.1,
                    0.25,
                    0.5,
                    1,
                    5,
                    15,
                ),
            )

        self.received = counter("events_received", "Incoming events before deduplication")
        self.stored = counter("events_stored", "New rows committed")
        self.duplicates = counter("duplicates", "Repeated event identifiers")
        self.dropped = counter("dropped_events", "Events dropped by explicit lateness policy")
        self.rejected = counter(
            "rejected_events", "Invalid or capacity-rejected events and requests"
        )
        self.buffered = counter(
            "buffered_events", "Events retained after transient destination errors"
        )
        self.reconnects = counter("reconnection_attempts", "Source and destination retry attempts")
        self.errors = counter("errors", "HTTP server errors and failed operations")
        self.http = counter("http_requests", "HTTP requests")
        self.rejected_body_bytes = Counter(
            "sensorflow_rejected_body_bytes",
            "Bytes observed up to and including the rejected HTTP body chunk",
            ("status",),
            registry=self.registry,
        )
        for status in ("413", "503"):
            self.rejected_body_bytes.labels(status)
        self.api_time = histogram("api_response_seconds", "Time until the API response starts")
        self.write_time = histogram("db_insert_seconds", "Time spent inserting measurement rows")
        self.processing = histogram(
            "processing_seconds", "Worker batch latency including journal and commit"
        )
        self.kafka_acknowledged = counter(
            "kafka_acknowledged", "Kafka input records with an acknowledged offset commit"
        )
        self.kafka_quarantined = counter(
            "kafka_quarantined", "Kafka records sent to a dead-letter topic including redeliveries"
        )
        self.kafka_partitions = gauge("kafka_partitions", "Currently assigned input partitions")
        self.kafka_lag = gauge(
            "kafka_lag_offsets",
            "Assigned high-water offsets minus post-commit positions, -1 if unknown",
        )
        self.kafka_lag.set(-1)
        self.kafka_lag_sample = gauge(
            "kafka_lag_sample_timestamp_seconds",
            "Unix time of the last complete Kafka lag observation",
        )
        self._backlog_metrics(gauge)
        self.relay_drops = counter("relay_drops", "Redis frames dropped or rejected")
        self.connections = gauge("active_connections", "Live WebSocket connections")
        self.queue = gauge("queue_depth", "Batches waiting in process")
        self.unseen = gauge("stream_drops", "Frames dropped for slow live clients")
        self.available = gauge(
            "sensors_available", "Registered sensors seen within their availability window"
        )
        self.sensors = gauge("sensors_total", "Registered sensors")
        self.memory = gauge("resident_memory_bytes", "Resident process memory")
        self.cpu = gauge("cpu_percent", "CPU consumption for this process, 100 percent per core")
        self.process.cpu_percent()
        if settings.tracing:
            self._configure_tracing(settings)

    def _backlog_metrics(self, gauge: Callable[[str, str], Gauge]) -> None:
        self.journal_pending = gauge(
            "journal_pending_events", "Events in active or leased local journal batches"
        )
        self.journal_failed = gauge(
            "journal_failed_events", "Events in quarantined local journal batches"
        )
        self.journal_undated = gauge(
            "journal_undated_events", "Pending events with no admission timestamp"
        )
        self.journal_age = gauge(
            "journal_oldest_seconds", "Age of oldest journal admission, -1 if unknown"
        )
        self.rules_due = gauge("rules_due", "Rules with a due timer check")
        self.rule_lateness = gauge(
            "rule_lateness_seconds", "Seconds since the earliest due timer check"
        )
        self.timer_faults = gauge(
            "timer_faults", "Rules with a recorded timer fault awaiting repair"
        )
        self.notifications_pending = gauge(
            "notifications_pending", "Pending notification intents including leased sends"
        )
        self.notification_age = gauge(
            "notification_oldest_seconds", "Seconds since oldest pending notification was created"
        )
        self.notifications_failed = gauge(
            "notifications_failed", "Notification intents that exhausted delivery attempts"
        )

    def _configure_tracing(self, settings: Settings) -> None:
        sdk = import_module("opentelemetry.sdk.trace")
        resources = import_module("opentelemetry.sdk.resources")
        self.provider = sdk.TracerProvider(
            resource=resources.Resource.create({"service.name": "sensorflow"})
        )
        if settings.otlp_endpoint and not settings.demo:
            exporter = import_module("opentelemetry.exporter.otlp.proto.http.trace_exporter")
            processor = import_module("opentelemetry.sdk.trace.export").BatchSpanProcessor
            self.provider.add_span_processor(
                processor(
                    exporter.OTLPSpanExporter(endpoint=settings.otlp_endpoint.get_secret_value())
                )
            )
        self.tracer = self.provider.get_tracer("sensorflow")

    def observe_backlogs(
        self, advisory: "AdvisoryBacklog", journal: "JournalBacklog | None"
    ) -> None:
        self.journal_pending.set(journal.pending if journal else -1)
        self.journal_failed.set(journal.failed if journal else -1)
        self.journal_undated.set(journal.undated if journal else -1)
        self.journal_age.set(-1 if not journal or journal.undated else journal.oldest_seconds or 0)
        self.rules_due.set(advisory.rules_due)
        self.rule_lateness.set(advisory.rule_lateness_seconds or 0)
        self.timer_faults.set(advisory.timer_faults)
        self.notifications_pending.set(advisory.notifications_pending)
        self.notification_age.set(advisory.oldest_notification_seconds or 0)
        self.notifications_failed.set(advisory.notifications_failed)

    def observe_lag(self, lag: int | None) -> None:
        self.kafka_lag.set(lag if lag is not None else -1)
        if lag is not None:
            self.kafka_lag_sample.set_to_current_time()

    def reject_body(self, status: int, size: int) -> None:
        if status not in {413, 503}:
            raise ValueError("unrecognized body limit status")
        self.rejected_body_bytes.labels(str(status)).inc(size)

    def span(self, name: str) -> AbstractContextManager[Any]:
        if self.tracer is None:
            return nullcontext()
        span: AbstractContextManager[Any] = self.tracer.start_as_current_span(
            name, record_exception=False, set_status_on_exception=False
        )

        return span

    def scrape(self, depth: int, connections: int, drops: int, available: int, total: int) -> bytes:
        self.queue.set(depth)
        self.connections.set(connections)
        self.unseen.set(drops)
        self.available.set(available)
        self.sensors.set(total)
        self.memory.set(self.process.memory_info().rss)
        self.cpu.set(self.process.cpu_percent())
        return generate_latest(self.registry)

    def close(self) -> None:
        if self.provider:
            self.provider.shutdown()
