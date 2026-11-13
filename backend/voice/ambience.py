"""Conservative local noise awareness; never classify people or transcribe bystanders."""

import asyncio
import logging
import math
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass

import numpy as np
from livekit import rtc

from voice.budget import flag, number

logger = logging.getLogger('orbit.voice.ambience')
NOISE_CHECK_IN = "I'm picking up a bit of background sound. Would you like me to keep things brief?"


@dataclass(frozen=True)
class AmbientSettings:
    enabled: bool = True
    rms_threshold: float = 0.018
    observe_seconds: float = 45

    @classmethod
    def from_env(cls):
        return cls(flag('ORBIT_AMBIENT_CHECK_IN', True),
                   number('ORBIT_AMBIENT_RMS_THRESHOLD', 0.018, 0.005, 0.2),
                   number('ORBIT_AMBIENT_OBSERVE_SECONDS', 45, 10, 120))


class AmbientWindow:
    """Require persistent sound across a quiet window, ignoring speech and echo."""
    def __init__(self, threshold=0.018):
        self.threshold = threshold
        self.frames = deque()
        self.last_foreground = -math.inf
        self.asked = False

    def foreground(self, now):
        self.last_foreground = now
        self.frames.clear()

    def observe(self, now, duration, rms, *, user_listening, agent_listening):
        if self.asked:
            return False
        if not user_listening or not agent_listening:
            self.foreground(now)
            return False
        if now - self.last_foreground < 1.25:
            return False
        if not (math.isfinite(rms) and math.isfinite(duration) and 0 < duration <= 0.2):
            return False
        self.frames.append((now, duration, rms >= self.threshold))
        while self.frames and now - self.frames[0][0] > 6:
            self.frames.popleft()
        observed = sum(item[1] for item in self.frames)
        noisy = sum(item[1] for item in self.frames if item[2])
        return observed >= 4 and noisy >= 3 and noisy / observed >= 0.7

    def claim(self):
        if self.asked:
            return False
        self.asked = True
        self.frames.clear()
        return True


def frame_rms(frame):
    samples = np.frombuffer(frame.data, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples)) / 32768) if samples.size else 0.0


def attach_ambient_check_in(ctx, session, participant_identity, *, settings=None, clock=None):
    settings = settings or AmbientSettings.from_env()
    if not settings.enabled or not participant_identity:
        return
    # Observe only the same participant selected for the call, never another track.
    participant = ctx.room.remote_participants.get(participant_identity)
    if participant is None:
        return
    now = clock or time.monotonic
    window = AmbientWindow(settings.rms_threshold)

    @session.on('user_input_transcribed')
    def foreground_text(event):
        if event.transcript.strip():
            window.foreground(now())

    async def observe():
        source = next((publication.source for publication in participant.track_publications.values()
                       if publication.kind == rtc.TrackKind.KIND_AUDIO), rtc.TrackSource.SOURCE_MICROPHONE)
        audio = rtc.AudioStream.from_participant(
            participant=participant, track_source=source,
            sample_rate=16000, num_channels=1, frame_size_ms=50, capacity=8,
        )
        try:
            async for event in audio:
                frame = event.frame
                ready = window.observe(now(), frame.samples_per_channel / frame.sample_rate,
                                       frame_rms(frame), user_listening=session.user_state == 'listening',
                                       agent_listening=session.agent_state == 'listening')
                if ready and window.claim():
                    # Speak directly, once, without an LLM/tool call. No crowd claim.
                    await session.say(NOISE_CHECK_IN, allow_interruptions=True)
                    return
        finally:
            await audio.aclose()

    async def run():
        try:
            await asyncio.wait_for(observe(), timeout=settings.observe_seconds)
        except asyncio.TimeoutError:
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            # Environmental awareness must never prevent the actual conversation.
            logger.debug('Ambient audio check unavailable', exc_info=True)

    task = asyncio.create_task(run(), name='orbit-ambient-check-in')

    async def cleanup(*_):
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    ctx.add_shutdown_callback(cleanup)
    return task
