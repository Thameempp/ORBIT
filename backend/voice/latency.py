"""Log provider/turn timings without sending call transcripts to another service."""

import logging
import math
import time

from livekit.agents.llm import ChatMessage

logger = logging.getLogger("orbit.voice.latency")
FIELDS = {
    "transcription_delay": "stt_final_ms",
    "end_of_turn_delay": "turn_end_ms",
    "llm_node_ttft": "llm_first_token_ms",
    "llm_node_ttfs": "llm_first_sentence_ms",
    "tts_node_ttfb": "tts_first_audio_ms",
    "e2e_latency": "response_ms",
}


def attach_latency_logging(session, *, room_name):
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
        timings = {}
        for field, label in FIELDS.items():
            value = item.metrics.get(field)
            if isinstance(value, (float, int)) and math.isfinite(value) and value >= 0:
                timings[label] = round(value * 1000)
        if timings:
            logger.info("Voice timing room=%s role=%s item=%s %s", room_name, item.role, item.id,
                        " ".join(f"{key}={value}" for key, value in timings.items()))
