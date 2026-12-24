"""Publish synthetic test values only to the loopback lab broker."""

import asyncio
import json
from uuid import uuid4

import aiomqtt


async def main() -> None:
    async with aiomqtt.Client("127.0.0.1", 1883) as client:
        for n in range(30):
            data = {
                "event_id": str(uuid4()),
                "value": 24 + 0.1 * n,
                "sequence_number": n,
                "metadata": {"simulated": True},
            }
            await client.publish("sensorflow/lab/temperature", json.dumps(data), qos=1)
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
