"""Browser-only worker lifecycle, separate from telephone dialing."""

import asyncio
from contextlib import suppress

from services.browser_voice import SESSION_SECONDS, room_name


async def prepare_browser_session(ctx, browser):
    if ctx.room.name != room_name(browser["session_id"]):
        raise ValueError("Browser voice room does not match the dispatch.")
    await ctx.connect()
    await asyncio.wait_for(ctx.wait_for_participant(identity=browser["participant_identity"]), timeout=30)


def limit_browser_session(ctx, session, *, seconds=SESSION_SECONDS):
    async def deadline():
        await asyncio.sleep(seconds)
        session.shutdown()
        with suppress(Exception):
            await ctx.delete_room()
        ctx.shutdown(reason="Browser conversation reached its time limit")

    task = asyncio.create_task(deadline())

    async def cleanup(*_):
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    ctx.add_shutdown_callback(cleanup)
