"""Join critical work before its owner releases connections on cancellation."""

import asyncio
from collections.abc import Callable
from contextlib import suppress


async def join[T](task: asyncio.Task[T]) -> T:
    """Delay caller cancellation until a bounded unit of work has settled.

    Shield alone leaves the operation running after its caller unwinds. A second
    cancellation during cleanup must not detach it either. Preserve a concurrent
    failure as the cause of cancellation, so a retry loop cannot swallow the stop.
    """
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError as cancelled:
        settled = asyncio.gather(task, return_exceptions=True)
        while not settled.done():
            with suppress(asyncio.CancelledError):
                await asyncio.shield(settled)
        if not task.cancelled() and (error := task.exception()) is not None:
            raise cancelled from error
        raise


async def database_call[**P, T](
    function: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs
) -> T:
    """Thread offload for operations whose owner may close the database on return."""
    return await join(asyncio.create_task(asyncio.to_thread(function, *args, **kwargs)))
