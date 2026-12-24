"""Real loopback frames against isolated, fixed test providers."""

import asyncio
import os
from contextlib import aclosing
from pathlib import Path

import pytest

from sensorflow.core import Settings
from sensorflow.protocols import SourceConfig, adapter
from sensorflow.protocols.collect import collect, load_source
from sensorflow.storage import Database

pytestmark = pytest.mark.optional


def config(protocol, endpoint, **changes):
    base = load_source(Path("configs/mqtt.yaml")).model_dump()
    return SourceConfig.model_validate(
        base
        | {"protocol": protocol, "endpoint": endpoint, "max_retries": 0, "timeout": 3}
        | changes
    )


async def sample(reader):
    async with aclosing(reader.events()) as stream:
        async with asyncio.timeout(8):
            return await anext(stream)


async def test_inbound_socket_with_bad_frame():
    from websockets.asyncio.server import serve

    async def mock(ws):
        await ws.send("invalid")
        await ws.send('{"value":1.25}')
        await ws.wait_closed()

    async with serve(mock, "127.0.0.1", 0) as server:
        reader = adapter(
            config("websocket", f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}")
        )
        assert (await sample(reader)).value == 1.25
        assert reader.health.rejected == 1
        assert not reader.health.connected


async def test_http_collection(tmp_path):
    methods = []

    async def respond(reader, writer):
        methods.append((await reader.readuntil(b"\r\n\r\n")).split()[0])
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\n25.6")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(respond, "127.0.0.1", 0)
    async with server:
        settings = Settings(home=tmp_path)
        cfg = config("http", f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/sample")
        assert await collect(cfg, count=1, settings=settings) == 1
        assert methods == [b"GET"]
        db = Database(settings.db_url)
        assert db.history("local")[0].value == 25.6
        db.close()


async def test_modbus_tcp():
    pytest.importorskip("pymodbus")
    requests = []

    async def respond(reader, writer):
        msg = await reader.readexactly(12)
        requests.append(msg)
        writer.write(msg[:2] + bytes.fromhex("0000000501040200f7"))
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(respond, "127.0.0.1", 0)
    async with server:
        source = load_source(Path("configs/modbus.yaml")).model_copy(
            update={
                "endpoint": f"tcp://127.0.0.1:{server.sockets[0].getsockname()[1]}",
                "max_retries": 0,
            }
        )
        event = await sample(adapter(source))
        assert event.value == pytest.approx(24.7)
        assert event.metadata["register_value"] == 247
        assert requests[0][2:] == bytes.fromhex("000000060104000c0001")


@pytest.mark.skipif(os.name != "posix", reason="pseudo-terminals require POSIX")
@pytest.mark.parametrize("mode", ["serial", "modbus_rtu"])
async def test_pseudo_terminal(mode):
    import pty

    pytest.importorskip("pymodbus")
    pytest.importorskip("serial_asyncio_fast")
    from pymodbus.framer import FramerRTU

    master, slave = pty.openpty()
    try:
        reader = adapter(config(mode, os.ttyname(slave), input_register=12))
        os.set_blocking(master, False)

        async def fixture():
            if mode == "serial":
                await reader.ready.wait()
                os.write(master, b"bad\n23.5\n")
            else:
                request = b""
                while len(request) < 8:
                    try:
                        request += os.read(master, 8)
                    except BlockingIOError:
                        await asyncio.sleep(0.01)
                assert request[:6] == bytes.fromhex("0104000c0001")
                payload = bytes.fromhex("01040200f7")
                os.write(master, payload + FramerRTU.compute_CRC(payload).to_bytes(2, "big"))

        async with asyncio.timeout(8):
            event, _ = await asyncio.gather(sample(reader), fixture())
            assert event.value == (23.5 if mode == "serial" else 247)
            assert reader.health.rejected == (1 if mode == "serial" else 0)
    finally:
        os.close(master)
        os.close(slave)


async def test_opcua_fixed_node(unused_tcp_port):
    ua = pytest.importorskip("asyncua")
    server = ua.Server()
    await server.init()
    endpoint = f"opc.tcp://127.0.0.1:{unused_tcp_port}/bench/"
    server.set_endpoint(endpoint)
    server.set_security_policy([ua.ua.SecurityPolicyType.NoSecurity])
    ns = await server.register_namespace("urn:sensorflow:fixture")
    node = await server.nodes.objects.add_variable(ns, "Temperature", 24.5)
    async with server:
        cfg = config("opcua", endpoint, node_id=node.nodeid.to_string())
        assert (await sample(adapter(cfg))).value == 24.5


@pytest.mark.infrastructure
async def test_mosquitto():
    aiomqtt = pytest.importorskip("aiomqtt")
    docker = pytest.importorskip("docker")
    client = docker.from_env()
    broker = client.containers.run(
        "eclipse-mosquitto:2.0.22",
        ["mosquitto", "-c", "/mosquitto-no-auth.conf"],
        detach=True,
        ports={"1883/tcp": ("127.0.0.1", None)},
    )
    try:
        broker.reload()
        port = int(broker.ports["1883/tcp"][0]["HostPort"])
        cfg = config("mqtt", f"mqtt://127.0.0.1:{port}", max_retries=5, retry_delay=0.1)
        reader = adapter(cfg)

        async def publish():
            await reader.ready.wait()
            async with aiomqtt.Client("127.0.0.1", port) as producer:
                await producer.publish(cfg.topic, b'{"value":42.75}', qos=1)

        async with asyncio.timeout(12):
            result, _ = await asyncio.gather(sample(reader), publish())
            assert result.value == 42.75 and result.source_protocol == "mqtt"
    finally:
        broker.remove(force=True, v=True)
        client.close()
