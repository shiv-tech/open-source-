"""Kafka tests never use a user-configured server."""

import asyncio
import base64
import socket
from dataclasses import dataclass
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from sensorflow.core import Settings
from sensorflow.core.runtime import Runtime
from sensorflow.domain import Device, SensorDefinition
from sensorflow.messaging import Envelope
from sensorflow.messaging.kafka import MAX_RECORD, DeadLetter, Publisher, Worker, options


def configuration(home, port=9092):
    return Settings(
        home=home,
        kafka_servers=f"127.0.0.1:{port}",
        kafka_security="PLAINTEXT",
        demo=False,
        database_url=None,
        redis_url=None,
        bootstrap_user=None,
        external_notifications=False,
        tracing=False,
        _env_file=None,
    )


def prepare(rt):
    rt.db.register(
        "local",
        [Device(id="mill", name="Test mill", simulated=True)],
        [
            SensorDefinition(
                id="tm1", name="Sample", sensor_type="temperature", unit="C", device_id="mill"
            )
        ],
    )


@dataclass
class Record:
    offset: int
    value: bytes | None
    key: bytes = b"local/tm1"
    partition: int = 0
    topic: str = "measurements"


def encode(event, org="local"):
    return Envelope(event=event, organization=org).model_dump_json().encode()


async def test_poison_and_commit_boundaries(tmp_path, event, monkeypatch):
    rt = Runtime(configuration(tmp_path))
    await rt.open()
    prepare(rt)
    worker = Worker(rt)
    send = AsyncMock()
    monkeypatch.setattr(worker.writer, "send", send)
    consumer = AsyncMock()
    server_rejected = event.model_copy(update={"event_id": uuid4(), "unit": "F"})
    later = event.model_copy(
        update={"event_id": uuid4(), "timestamp": event.timestamp + timedelta(seconds=1)}
    )
    records = [
        Record(0, encode(event)),
        Record(1, encode(server_rejected)),
        Record(2, encode(later)),
        Record(3, b"{"),
        Record(4, encode(event, "other")),
        Record(5, encode(event), b"other/tm1"),
        Record(6, None),
        Record(7, b"z" * (MAX_RECORD + 1)),
        Record(8, encode(later)),
    ]
    try:
        await worker.consume_partition(consumer, "p", [])
        consumer.commit.assert_not_called()
        await worker.consume_partition(consumer, "p", records)
        consumer.commit.assert_awaited_once_with({"p": 9})
        assert worker.health.quarantined == 6 and worker.health.acknowledged == 9
        assert rt.metrics.registry.get_sample_value("sensorflow_kafka_quarantined_total") == 6
        assert rt.metrics.registry.get_sample_value("sensorflow_kafka_acknowledged_total") == 9
        assert rt.db.count("local") == 2 and rt.db.count("other") == 0
        assert rt.db.history("local")[0].raw == later
        letters = [DeadLetter.model_validate_json(c.args[2]) for c in send.await_args_list]
        assert [letter.offset for letter in letters] == [1, 3, 4, 5, 6, 7]
        assert (
            letters[-1].truncated and len(base64.b64decode(letters[-1].content_b64)) == MAX_RECORD
        )
        assert all(c.args[0].endswith(".dead") for c in send.await_args_list)
        consumer.reset_mock()
        send.side_effect = TimeoutError()
        with pytest.raises(TimeoutError):
            await worker.consume_partition(consumer, "p", [records[3]])
        consumer.commit.assert_not_called()
        with monkeypatch.context() as patch:

            def unavailable(*args):
                raise OperationalError("offline", None, OSError())

            patch.setattr(rt.db, "commit", unavailable)
            with pytest.raises(OperationalError):
                await worker.consume_partition(consumer, "p", [records[0]])
            consumer.commit.assert_not_called()
        # An offset commit failure redelivers a SQL receipt, never a second measurement.
        consumer.commit.side_effect = ConnectionError("rebalance")
        with pytest.raises(ConnectionError):
            await worker.consume_partition(consumer, "p", [records[0]])
        consumer.commit.side_effect = None
        await worker.consume_partition(consumer, "p", [records[0]])
        assert rt.db.count("local") == 2
        assert rt.metrics.recent["local"].duplicates == 3
    finally:
        await rt.close()


async def test_transport_settings(tmp_path, event):
    local = configuration(tmp_path)
    assert options(local)["security_protocol"] == "PLAINTEXT"
    with pytest.raises(PermissionError):
        await Publisher(local).publish("another", event)
    assert Envelope(organization="mine", event=event).key == b"mine/tm1"
    with pytest.raises(ValueError, match="SERVERS"):
        options(Settings())
    for invalid in [
        {"kafka_servers": "host"},
        {"kafka_servers": "host:90", "kafka_security": "PLAINTEXT"},
        {"kafka_servers": "host:9092", "kafka_security": "SASL_SSL"},
        {"kafka_servers": "host:90", "kafka_username": "name"},
        {"kafka_servers": "localhost:123", "demo": True},
        {"kafka_servers": "host:70000"},
        {"kafka_servers": "user@host:9092"},
        {"redis_url": "redis://remote:6379"},
        {"redis_url": "https://localhost"},
        {"redis_url": "redis://localhost", "demo": True},
        {"simulator_enabled": False, "demo": True},
    ]:
        with pytest.raises(ValueError):
            Settings(**invalid)
    secure = Settings(
        kafka_servers="example.invalid:9093",
        kafka_username="user",
        kafka_password=str(uuid4()),
        kafka_security="SASL_SSL",
    )
    assert options(secure)["ssl_context"].check_hostname
    assert options(secure)["sasl_plain_username"] == "user"


@pytest.fixture
def kafka_port():
    docker = pytest.importorskip("docker")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = docker.from_env()
    env = {
        "KAFKA_NODE_ID": "1",
        "KAFKA_PROCESS_ROLES": "broker,controller",
        "KAFKA_LISTENERS": "CLIENT://:9092,INTERNAL://:29092,CONTROLLER://:9093",
        "KAFKA_ADVERTISED_LISTENERS": f"CLIENT://127.0.0.1:{port},INTERNAL://localhost:29092",
        "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "CLIENT:PLAINTEXT,INTERNAL:PLAINTEXT,CONTROLLER:PLAINTEXT",
        "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
        "KAFKA_INTER_BROKER_LISTENER_NAME": "INTERNAL",
        "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
        "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
        "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1",
        "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
        "KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
        "KAFKA_NUM_PARTITIONS": "3",
        "KAFKA_HEAP_OPTS": "-Xms256m -Xmx512m",
    }
    server = client.containers.run(
        "apache/kafka:4.2.0", detach=True, ports={"9092/tcp": ("127.0.0.1", port)}, environment=env
    )
    try:
        import time

        until = time.monotonic() + 90
        while time.monotonic() < until:
            logs = server.logs(tail=100)
            if b"Kafka Server started" in logs:
                break
            server.reload()
            if server.status == "exited":
                pytest.fail(logs[-1500:].decode(errors="replace"))
            time.sleep(0.4)
        else:
            pytest.fail("Kafka startup timed out\n" + server.logs(tail=5).decode(errors="replace"))
        yield port
    finally:
        server.remove(force=True, v=True)
        client.close()


async def wait_for_count(worker, number):
    async with asyncio.timeout(60), worker.progress:
        await worker.progress.wait_for(lambda: worker.health.acknowledged >= number)


@pytest.mark.infrastructure
async def test_real_kraft_offsets_dead_letter_and_rejoin(kafka_port, event, tmp_path, monkeypatch):
    kafka = pytest.importorskip("aiokafka")
    settings = configuration(tmp_path, kafka_port)
    rt = Runtime(settings)
    await rt.open()
    prepare(rt)
    writer = Publisher(settings)
    worker = Worker(rt)
    second = Worker(rt)
    tasks = []
    caught_up = asyncio.Event()
    observe = rt.metrics.observe_lag

    def record_sample(offsets):
        observe(offsets)
        if offsets == 0:
            caught_up.set()

    monkeypatch.setattr(rt.metrics, "observe_lag", record_sample)
    dead = kafka.AIOKafkaConsumer(
        settings.kafka_topic + ".dead",
        **options(settings),
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    try:
        await writer.publish("local", event)
        await writer.publish("local", event)
        await writer.send(settings.kafka_topic, b"local/tm1", b"malformed")
        tasks.append(asyncio.create_task(worker.run()))
        await wait_for_count(worker, 3)
        assert worker.health.ready and worker.health.quarantined == 1
        assert rt.metrics.registry.get_sample_value("sensorflow_kafka_partitions") == 3
        await asyncio.wait_for(caught_up.wait(), 15)
        assert rt.metrics.registry.get_sample_value("sensorflow_kafka_lag_offsets") == 0
        assert (
            rt.metrics.registry.get_sample_value("sensorflow_kafka_lag_sample_timestamp_seconds")
            > 0
        )
        assert rt.db.count("local") == 1
        async with asyncio.timeout(30):
            await dead.start()
            msg = await dead.getone()
            content = DeadLetter.model_validate_json(msg.value)
            assert content.offset == 2 and base64.b64decode(content.content_b64) == b"malformed"
        worker.stop.set()
        await asyncio.wait_for(tasks[0], 20)
        assert rt.metrics.registry.get_sample_value("sensorflow_kafka_partitions") == 0
        assert rt.metrics.registry.get_sample_value("sensorflow_kafka_lag_offsets") == -1
        tasks.append(asyncio.create_task(second.run()))
        later = event.model_copy(
            update={"timestamp": event.timestamp + timedelta(seconds=1), "event_id": uuid4()}
        )
        await writer.publish("local", later)
        await wait_for_count(second, 1)
        assert second.health.acknowledged == 1 and rt.db.count("local") == 2
        assert rt.db.history("local")[0].raw == later
    finally:
        worker.stop.set()
        second.stop.set()
        await dead.stop()
        await writer.close()
        await asyncio.gather(*tasks)
        await rt.close()


def test_stream_requires_authorized_workspace_and_stable_ids(tmp_path, event, monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from sensorflow.api import create_app

    password = str(uuid4())
    settings = configuration(tmp_path).model_copy(
        update={"bootstrap_user": "root", "bootstrap_password": SecretStr(password)}
    )
    app = create_app(settings)
    rt = app.state.runtime
    publish = AsyncMock()
    monkeypatch.setattr(rt.publisher, "publish", publish)
    body = event.model_dump(mode="json")
    with TestClient(app, base_url="https://test.local") as api:
        prepare(rt)
        url = "/api/v1/stream"
        assert api.post(url, json=body).status_code == 401
        login = api.post("/api/v1/auth/login", json={"username": "root", "password": password})
        assert login.status_code == 200
        headers = {"X-CSRF-Token": api.cookies["sf_csrf"]}

        def post(data):
            return api.post(url, json=data, headers=headers)

        assert post({k: v for k, v in body.items() if k != "event_id"}).status_code == 422
        assert post({**body, "sensor_id": "unknown"}).status_code == 422
        rt.settings.kafka_org = "other"
        assert post(body).status_code == 403
        rt.settings.kafka_org = "local"
        publish.assert_not_called()
        response = post(body)
        assert response.status_code == 202 and response.json()["event_id"] == body["event_id"]
        assert publish.await_args.args[1].source_protocol == "http"
        assert rt.db.count("local") == 0
        publish.side_effect = TimeoutError()
        assert post(body).status_code == 503
        publish.side_effect = ValueError()
        assert post(body).status_code == 422


def test_worker_probes_and_reconnect(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from sensorflow.messaging.service import create_worker

    pytest.importorskip("aiokafka")
    with pytest.raises(ValueError, match="demo"):
        create_worker(Settings(home=tmp_path, demo=True))
    from pydantic import SecretStr

    token = str(uuid4())
    app = create_worker(
        configuration(tmp_path).model_copy(update={"metrics_token": SecretStr(token)})
    )
    w = app.state.worker

    async def session():
        if w.health.retries == 0:
            raise ConnectionError("test interruption")
        await w.stop.wait()

    monkeypatch.setattr(w, "_session", session)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/readiness").status_code == 503
        assert client.get("/metrics").status_code == 401
        scrape = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        assert scrape.status_code == 200
        assert "sensorflow_journal_pending_events -1.0" in scrape.text
        assert "sensorflow_journal_oldest_seconds -1.0" in scrape.text
        assert not app.state.runtime.ingest.journal.path.exists()
        assert client.get("/api/v1/devices").status_code == 404
        w.health.connected = True
        w.health.last_poll = time.monotonic()
        assert client.get("/readiness").status_code == 200
        assert w.health.retries == 1

        failure = OperationalError("private-statement", None, OSError("private-cause"))
        with patch.object(app.state.runtime.db, "ping", side_effect=failure):
            unavailable = client.get("/readiness")
            assert unavailable.status_code == 503 and "private-" not in unavailable.text
            assert client.get("/health").status_code == 200
        assert client.get("/readiness").status_code == 200

        async def stop_maintenance():
            task = app.state.runtime.maintenance[0]
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        client.portal.call(stop_maintenance)
        assert client.get("/health").status_code == 503
        assert client.get("/readiness").status_code == 503
    assert w.stop.is_set()


@pytest.mark.infrastructure
async def test_two_workers_share_postgres_and_relay_to_api(
    kafka_port, postgres_url, redis_instance, tmp_path, event
):
    """Synthetic trajectory from browser session through two live consumers and back."""
    import secrets
    from contextlib import AsyncExitStack

    import httpx

    from sensorflow.api import create_app
    from sensorflow.domain import Reading
    from sensorflow.messaging.service import create_worker

    pytest.importorskip("aiokafka")
    pytest.importorskip("redis.asyncio")
    _, redis_url = redis_instance
    password = secrets.token_hex(20)
    common = {
        "database_url": postgres_url,
        "redis_url": redis_url,
        "kafka_security": "PLAINTEXT",
        "kafka_servers": f"127.0.0.1:{kafka_port}",
        "simulator_enabled": False,
        "demo": False,
        "external_notifications": False,
        "tracing": False,
        "_env_file": None,
    }
    server = create_app(
        Settings(
            **common, home=tmp_path / "api", bootstrap_user="root", bootstrap_password=password
        )
    )
    rt = server.state.runtime
    workers = [create_worker(Settings(**common, home=tmp_path / str(n))) for n in (0, 1)]
    async with (
        AsyncExitStack() as stack,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server), base_url="https://test.local"
        ) as api,
    ):
        await stack.enter_async_context(server.router.lifespan_context(server))
        await asyncio.wait_for(rt.relay.connected.wait(), timeout=10)
        prepare(rt)
        response = await api.post(
            "/api/v1/auth/login", json={"username": "root", "password": password}
        )
        assert response.status_code == 200
        api.headers["X-CSRF-Token"] = api.cookies["sf_csrf"]
        rule = {
            "name": "High bench temperature",
            "sensor_id": "tm1",
            "kind": "high",
            "threshold": 9,
        }
        assert (await api.post("/api/v1/alert-rules", json=rule)).status_code == 201

        async def publish(row):
            receipt = await api.post("/api/v1/stream", json=row.model_dump(mode="json"))
            assert receipt.status_code == 202 and receipt.json()["event_id"] == str(row.event_id)

        await publish(event)
        await publish(event)
        assert rt.db.count("local") == 0
        with (
            rt.hub.subscribe("local", "measurements") as samples,
            rt.hub.subscribe("local", "alerts") as alerts,
            rt.hub.subscribe("different", "measurements") as unrelated,
        ):
            for app in workers:
                await stack.enter_async_context(app.router.lifespan_context(app))
            async with asyncio.timeout(60):
                for app in workers:
                    worker = app.state.worker
                    async with worker.progress:
                        await worker.progress.wait_for(lambda w=worker: w.health.ready)
                first = Reading.model_validate_json(await samples.get())
                assert first.raw.event_id == event.event_id and first.raw.source_protocol == "http"
                assert "High bench temperature" in await alerts.get()
            sensors = [
                SensorDefinition(
                    id=f"channel-{i}",
                    name=f"Channel {i}",
                    device_id="mill",
                    sensor_type="temperature",
                    unit="C",
                )
                for i in range(24)
            ]
            rt.db.register("local", [], sensors)
            ids = set()
            for sensor in sensors:
                item = event.model_copy(update={"sensor_id": sensor.id, "event_id": uuid4()})
                ids.add(item.event_id)
                await publish(item)
            async with asyncio.timeout(30):
                received = {
                    Reading.model_validate_json(await samples.get()).raw.event_id for _ in sensors
                }
                for app in workers:
                    stats = app.state.runtime.metrics.recent["local"]
                    await wait_for_count(app.state.worker, stats.inserted + stats.duplicates)
                assert sum(app.state.worker.health.acknowledged for app in workers) == 26
            assert received == ids and unrelated.empty() and samples.empty()
            assert all(app.state.worker.health.acknowledged > 0 for app in workers)
            assert sum(app.state.runtime.metrics.recent["local"].duplicates for app in workers) == 1
            assert rt.db.count("local") == 25
            assert len((await api.get("/api/v1/alerts")).json()) == 1
            latest = await api.get("/api/v1/sensors/tm1/latest")
            assert latest.json()["raw"]["event_id"] == str(event.event_id)
            assert (await rt.relay.cached("local", "tm1")) == first


async def test_unidentified_replays_must_never_generate_new_receipts(tmp_path, event, monkeypatch):
    """Broker-side validation must also cover records written outside the API."""
    rt = Runtime(configuration(tmp_path))
    await rt.open(worker_only=True)
    prepare(rt)
    worker = Worker(rt)
    send = AsyncMock()
    monkeypatch.setattr(worker.writer, "send", send)
    consumer = AsyncMock()
    anonymous = (
        Envelope(organization="local", event=event)
        .model_dump_json(exclude={"event": {"event_id"}})
        .encode()
    )
    records = [Record(8, anonymous), Record(9, encode(event))]
    try:
        for _ in range(2):
            await worker.consume_partition(consumer, "p", records)
        assert rt.db.count("local") == 1
        assert [r.raw.event_id for r in rt.db.history("local")] == [event.event_id]
        assert worker.health.quarantined == 2 and send.await_count == 2
        assert consumer.commit.await_count == 2
        consumer.commit.assert_awaited_with({"p": 10})
        assert send.await_args_list[0].args[1] == send.await_args_list[1].args[1]
        send.side_effect = TimeoutError()
        with pytest.raises(TimeoutError):
            await worker.consume_partition(consumer, "p", records)
        assert consumer.commit.await_count == 2
    finally:
        await rt.close()


async def test_unhealthy_destination_rule_does_not_quarantine_valid_broker_input(
    tmp_path, event, monkeypatch
):
    from sensorflow.alerts import Rule, service
    from sensorflow.core.ports import InvalidStoredState
    from sensorflow.storage.schema import rule_state

    rt = Runtime(configuration(tmp_path))
    await rt.open(worker_only=True)
    try:
        prepare(rt)
        service.create_rule(
            rt.db,
            "local",
            Rule(id="watch", name="Monitor", sensor_id="tm1", kind="high", threshold=50),
        )
        with rt.db.engine.begin() as conn:
            conn.execute(rule_state.update().values(state={"open_id": "missing"}))
        worker = Worker(rt)
        send, consumer = AsyncMock(), AsyncMock()
        monkeypatch.setattr(worker.writer, "send", send)
        rows = [Record(9, encode(event))]
        with pytest.raises(InvalidStoredState):
            await worker.consume_partition(consumer, "p", rows)
        consumer.commit.assert_not_called()
        send.assert_not_called()
        assert rt.db.count("local") == 0
        with rt.db.engine.begin() as conn:
            conn.execute(rule_state.update().values(state={}))
        await worker.consume_partition(consumer, "p", rows)
        consumer.commit.assert_awaited_once_with({"p": 10})
        assert rt.db.history("local")[0].raw == event
    finally:
        await rt.close()


class LagProbe:
    def __init__(self, end, positions):
        self.end, self.positions = end, positions
        self.revoked = False

    def assignment(self):
        return set() if self.revoked else set(self.end)

    def highwater(self, partition):
        return self.end[partition]

    async def position(self, partition):
        return self.positions[partition]


async def test_offset_lag_is_unknown_for_incomplete_or_changing_assignments(monkeypatch):
    from sensorflow.messaging import kafka

    consumer = LagProbe({"p": 19, "q": 30}, {"p": 17, "q": 22})
    assigned = consumer.assignment()
    assert await kafka.offset_lag(consumer, assigned) == 10
    assert await kafka.offset_lag(consumer, set()) is None
    assert await kafka.offset_lag(consumer, {"q"}) is None
    consumer.end["p"] = None
    assert await kafka.offset_lag(consumer, assigned) is None
    consumer.end["p"] = 16
    assert await kafka.offset_lag(consumer, assigned) is None
    consumer.end["p"] = 17

    async def revoke(partition):
        consumer.revoked = True
        return 17

    monkeypatch.setattr(consumer, "position", revoke)
    assert await kafka.offset_lag(consumer, assigned) is None
    consumer.revoked = False
    monkeypatch.setattr(consumer, "position", AsyncMock(side_effect=RuntimeError("no assignment")))
    assert await kafka.offset_lag(consumer, assigned) is None

    async def slow(_):
        await asyncio.Future()

    monkeypatch.setattr(consumer, "position", slow)
    assert await asyncio.wait_for(kafka.offset_lag(consumer, assigned), 1) is None


@pytest.mark.optional
async def test_lag_only_sampled_after_successful_offset_commit(tmp_path, event, monkeypatch):
    kafka = pytest.importorskip("aiokafka")
    rt = Runtime(configuration(tmp_path))
    worker = Worker(rt)
    await rt.open(worker_only=True)
    prepare(rt)
    samples = rt.metrics.registry.get_sample_value
    metric = "sensorflow_kafka_lag_offsets"
    consumer = LagProbe({"p": 11}, {"p": 6})
    consumer.start = AsyncMock()
    consumer.stop = AsyncMock()
    consumer.getmany = AsyncMock(return_value={"p": [Record(5, encode(event))]})
    consumer.commit = AsyncMock(side_effect=ConnectionError("lost assignment"))
    monkeypatch.setattr(kafka, "AIOKafkaConsumer", lambda *a, **kw: consumer)
    try:
        assert samples(metric) == -1
        with pytest.raises(ConnectionError):
            await worker._session()
        assert rt.db.count("local") == 1
        assert samples(metric) == -1
        assert samples("sensorflow_kafka_lag_sample_timestamp_seconds") == 0
        seen = []

        async def poll(**_kwargs):
            if seen:
                assert samples(metric) == 5
                assert samples("sensorflow_kafka_lag_sample_timestamp_seconds") > 0
                worker.stop.set()
                return {}
            seen.append(True)
            return {"p": [Record(5, encode(event))]}

        consumer.getmany = poll
        consumer.commit.side_effect = None
        await asyncio.wait_for(worker._session(), 3)
        assert samples(metric) == -1
        assert consumer.stop.await_count == 2
        assert worker.health.acknowledged == 1
        assert rt.db.count("local") == 1
    finally:
        await rt.close()


@pytest.mark.optional
async def test_publication_wraps_broker_errors_and_preserves_unexpected_errors(tmp_path, event):
    kafka = pytest.importorskip("aiokafka")
    publisher = Publisher(configuration(tmp_path))
    publisher._producer = AsyncMock()
    send = publisher._producer.send_and_wait
    try:
        send.side_effect = kafka.errors.KafkaError("broker detail")
        with pytest.raises(ConnectionError, match="publication failed"):
            await publisher.publish("local", event)
        send.side_effect = TypeError("code error")
        with pytest.raises(TypeError, match="code error"):
            await publisher.publish("local", event)
    finally:
        await publisher.close()
