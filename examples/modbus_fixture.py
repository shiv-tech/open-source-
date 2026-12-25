"""One read-only input register served on localhost for the acquisition tutorial."""

import asyncio
import struct
from collections.abc import Callable
from contextlib import suppress


def temperature() -> int:
    return 247


async def respond(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    *,
    sample: Callable[[], int | None] = temperature,
) -> None:
    try:
        with suppress(asyncio.IncompleteReadError):
            while True:
                request = await reader.readexactly(12)
                # Unit 1, function 04, address 12, quantity 1. Decline everything else.
                if request[2:] != bytes.fromhex("000000060104000c0001"):
                    return
                value = sample()
                if value is None:  # Simulate a broken link before replying.
                    return
                writer.write(
                    request[:2] + bytes.fromhex("00000005010402") + struct.pack(">H", value)
                )
                await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def main() -> None:
    server = await asyncio.start_server(respond, "127.0.0.1", 15020)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
