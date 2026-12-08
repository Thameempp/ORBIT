"""Collect SDK turn metrics without retaining the conversation text."""

import asyncio
import logging
import math
import time
from collections import OrderedDict
from uuid import uuid4

from livekit.agents.llm import ChatMessage

from services.voice_latency import VoiceLatencyStore

logger = logging.getLogger("orbit.voice.latency")
FIELDS = {
    "transcription_delay": "stt_final_ms",
    "end_of_turn_delay": "endpoint_ms",
    "llm_node_ttft": "llm_first_token_ms",
    "tts_node_ttfb": "tts_first_byte_ms",
    "e2e_latency": "first_audio_ms",
}
LEGACY_LABELS = {'endpoint_ms': 'turn_end_ms', 'tts_first_byte_ms': 'tts_first_audio_ms', 'first_audio_ms': 'response_ms'}


def milliseconds(value):
    if isinstance(value, (float, int)) and math.isfinite(value) and value >= 0:
        return round(value * 1000)
    return None


class TurnLatency:
    def __init__(self, store_factory=VoiceLatencyStore):
        self.store_factory = store_factory
        self.store = None
        self.turns = OrderedDict()
        self.pending = {}
        self.flush_task = None

    def record(self, item):
        reported = item.metrics
        if item.role == 'user':
            speech_end = milliseconds(reported.get('stopped_speaking_at'))
            if speech_end is None:
                return
            self.turns[speech_end] = (uuid4().hex, {})
            if len(self.turns) > 32:
                self.turns.popitem(last=False)
        elif item.role == 'assistant':
            first_audio = milliseconds(reported.get('started_speaking_at'))
            elapsed = milliseconds(reported.get('e2e_latency'))
            if first_audio is None or elapsed is None:
                return
            expected = first_audio - elapsed
            speech_end = next((key for key in (expected, expected - 1, expected + 1) if key in self.turns), None)
            if speech_end is None:
                return
        else:
            return
        turn_id, stages = self.turns[speech_end]
        for field, stage in FIELDS.items():
            value = milliseconds(reported.get(field))
            if value is not None:
                stages.setdefault(stage, value)
        self.pending[turn_id] = (speech_end / 1000, dict(stages))
        if self.flush_task is None or self.flush_task.done():
            self.flush_task = asyncio.create_task(self.flush())
        return {'speech_end_unix_ms': speech_end, **stages}

    def save(self, batch):
        if self.store is None:
            self.store = self.store_factory()
        self.store.save(batch)

    async def flush(self):
        while self.pending:
            batch, self.pending = self.pending, {}
            try:
                await asyncio.to_thread(self.save, batch)
            except Exception:
                logger.exception('Could not save voice latency')

    async def close(self):
        if self.flush_task:
            await self.flush_task


def attach_latency_logging(session, *, room_name):
    recorder = TurnLatency()
    running_tools = {}

    @session.on('tool_execution_updated')
    def tool_timing(event):
        update = event.update
        if update.type == 'tool_call_started':
            call = update.function_call
            running_tools[call.call_id] = (time.monotonic(), call.name)
        elif update.type == 'tool_call_ended':
            started = running_tools.pop(update.call_id, None)
            if started:
                logger.info('Voice tool timing room=%s tool=%s status=%s tool_ms=%d',
                            room_name, started[1], update.status, round((time.monotonic() - started[0]) * 1000))

    @session.on('close')
    def clear_tools(_):
        running_tools.clear()

    @session.on("conversation_item_added")
    def on_item(event):
        item = event.item
        if not isinstance(item, ChatMessage):
            return
        timings = recorder.record(item) or {
            LEGACY_LABELS.get(stage, stage): value for field, stage in FIELDS.items()
            if (value := milliseconds(item.metrics.get(field))) is not None
        }
        if timings:
            logger.info("Voice timing room=%s role=%s %s", room_name, item.role,
                        " ".join(f"{key}={value}" for key, value in timings.items()))

    return recorder
