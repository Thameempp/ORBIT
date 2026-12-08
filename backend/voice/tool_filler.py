"""Use the SDK's interruption-aware tool filler for slow reads."""

import os
from weakref import WeakSet

spoken_turns = WeakSet()


async def with_filler(context, operation):
    if context is None or os.getenv('ORBIT_TOOL_FILLER', 'true').lower() != 'true':
        return await operation()
    speech = context.speech_handle

    def acknowledge(_):
        if speech in spoken_turns:
            return None
        spoken_turns.add(speech)
        return context.session.say('One moment.', add_to_chat_ctx=False, allow_interruptions=True)

    async with context.with_filler(acknowledge, delay=.85):
        return await operation()
