"""Own SIGTERM only while the command line runs a read-only collector."""

import asyncio
import os
import signal
import threading
from pathlib import Path

from sensorflow.protocols.collect import collect, load_source


async def run_collector(file: Path, count: int | None) -> int | None:
    """Return a completed count, or None after an orderly termination request."""
    config = load_source(file)
    if (
        os.name != "posix"
        or threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signal.SIGTERM) != signal.SIG_DFL
    ):
        # Embedded callers and other platforms keep their own signal policy.
        return await collect(config, count=count)

    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    termination = object()

    def stop() -> None:
        # Do not interrupt an in-progress disconnect or journal drain a second time.
        if not task.cancelling():
            task.cancel(termination)

    loop.add_signal_handler(signal.SIGTERM, stop)
    try:
        return await collect(config, count=count)
    except asyncio.CancelledError as exc:
        if exc.args != (termination,) or task.uncancel():
            raise
        if exc.__cause__ is not None:
            # A joined database operation failed while the request was pending.
            raise exc.__cause__ from None
        return None
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
