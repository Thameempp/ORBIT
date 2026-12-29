# Serialize voice writes while letting read-only tools run concurrently.
# A nested operation, such as preparing a list during a move, shares its caller's lock.
import asyncio
from contextlib import suppress


async def serialize_write(lock, owned, operation):
    started = asyncio.Event()

    async def write():
        async with lock:
            started.set()
            token = owned.set(True)
            try:
                return await operation()
            finally:
                owned.reset(token)

    # The child keeps the lock through repeated cancellation of its caller.
    task = asyncio.create_task(write())
    task.add_done_callback(_observe_completion)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if not started.is_set():
            task.cancel()
        # A second cancellation can interrupt the wait, but the child still owns the lock.
        with suppress(asyncio.CancelledError):
            await asyncio.shield(task)
        raise


def _observe_completion(task):
    # Retrieve late failures even when the SDK has already stopped waiting.
    if not task.cancelled():
        task.exception()
