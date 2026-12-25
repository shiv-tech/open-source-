"""Narrow transport boundaries. Import drivers only for the selected source."""

import ssl
from importlib import import_module
from typing import Any
from urllib.parse import urlsplit

from sensorflow.protocols import MAX_MESSAGE, Reader


class MqttReader(Reader):
    client: Any = None
    messages: Any = None

    async def connect(self) -> None:
        cfg = self.config
        url = urlsplit(cfg.endpoint)
        secure = url.scheme == "mqtts"
        self.client = import_module("aiomqtt").Client(
            url.hostname,
            port=url.port or (8883 if secure else 1883),
            username=cfg.username,
            password=cfg.password.get_secret_value() if cfg.password else None,
            tls_context=ssl.create_default_context() if secure else None,
            max_queued_incoming_messages=256,
            timeout=cfg.timeout,
        )
        await self.client.__aenter__()
        await self.client.subscribe(cfg.topic, qos=1)
        self.messages = aiter(self.client.messages)

    async def receive(self) -> object:
        return (await anext(self.messages)).payload

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            self.messages = None
            await client.__aexit__(None, None, None)


class ModbusReader(Reader):
    polling = True
    client: Any = None

    async def connect(self) -> None:
        cfg = self.config
        driver = import_module("pymodbus.client")
        kwargs = {"timeout": cfg.timeout, "retries": 0, "reconnect_delay": 0}
        if cfg.protocol == "modbus_tcp":
            url = urlsplit(cfg.endpoint)
            self.client = driver.AsyncModbusTcpClient(url.hostname, port=url.port or 502, **kwargs)
        else:
            self.client = driver.AsyncModbusSerialClient(
                cfg.endpoint, baudrate=cfg.baudrate, **kwargs
            )
        if not await self.client.connect():
            raise ConnectionError("Modbus connection failed")

    async def receive(self) -> object:
        result = await self.client.read_input_registers(
            self.config.input_register, count=1, device_id=self.config.unit_id
        )
        if result.isError() or len(result.registers) != 1:
            raise OSError("invalid input register response")
        return result.registers[0]

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            client.close()


class OpcUaReader(Reader):
    polling = True
    client: Any = None
    node: Any = None

    async def connect(self) -> None:
        self.client = import_module("asyncua").Client(
            self.config.endpoint, timeout=self.config.timeout
        )
        await self.client.connect()
        node = import_module("asyncua").ua.NodeId.from_string(self.config.node_id)
        self.node = self.client.get_node(node)

    async def receive(self) -> object:
        return await self.node.read_value()

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            self.node = None
            await client.disconnect()


class SerialReader(Reader):
    writer: Any = None
    reader: Any = None

    async def connect(self) -> None:
        self.reader, self.writer = await import_module(
            "serial_asyncio_fast"
        ).open_serial_connection(
            url=self.config.endpoint, baudrate=self.config.baudrate, limit=MAX_MESSAGE
        )

    async def receive(self) -> object:
        line = await self.reader.readline()
        if not line:
            raise ConnectionError("serial port disconnected")
        return line

    async def close(self) -> None:
        if self.writer is not None:
            writer, self.writer = self.writer, None
            self.reader = None
            writer.close()
            await writer.wait_closed()


class HttpReader(Reader):
    polling = True
    client: Any = None

    async def connect(self) -> None:
        self.client = import_module("httpx").AsyncClient(
            timeout=self.config.timeout, follow_redirects=False
        )

    async def receive(self) -> object:
        async with self.client.stream(
            "GET", self.config.endpoint, headers={"Accept-Encoding": "identity"}
        ) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_raw():
                if len(data) + len(chunk) > MAX_MESSAGE:
                    raise ValueError("response too large")
                data.extend(chunk)
            return data

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            await client.aclose()


class SocketReader(Reader):
    client: Any = None

    async def connect(self) -> None:
        from websockets.asyncio.client import connect

        self.client = await connect(
            self.config.endpoint,
            max_size=MAX_MESSAGE,
            max_queue=64,
            open_timeout=self.config.timeout,
            close_timeout=self.config.timeout,
        )

    async def receive(self) -> object:
        return await self.client.recv()

    async def close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            await client.close()
