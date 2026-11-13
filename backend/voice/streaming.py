"""Incremental text input for native streaming TTS, with bounded phrase delay."""

import asyncio
import re
from uuid import uuid4

from livekit.agents.tokenize import SentenceStream, SentenceTokenizer, TokenData
from voice.budget import number


class StreamingPhraseTokenizer(SentenceTokenizer):
    """Emit short phrases without waiting for sentence completion or LLM EOF.

    The provider keeps a single synthesis context across these chunks. Complete
    word boundaries avoid breaking LLM subword tokens, URLs and decimals. Text
    left inside an unfinished word waits for its boundary or explicit EOF.
    """

    def __init__(self, *, first_chars=24, chunk_chars=64, max_delay=.18):
        if not 4 <= first_chars <= chunk_chars <= 240 or not .01 <= max_delay <= 1:
            raise ValueError('Streaming TTS requires 4 <= first_chars <= chunk_chars <= 240 and a delay of 0.01-1 seconds.')
        self.first_chars, self.chunk_chars, self.max_delay = first_chars, chunk_chars, max_delay

    @classmethod
    def from_env(cls):
        return cls(first_chars=number('ORBIT_TTS_FIRST_CHUNK_CHARS', 24, 4, 120, integer=True),
                   chunk_chars=number('ORBIT_TTS_STREAM_CHUNK_CHARS', 64, 8, 240, integer=True),
                   max_delay=number('ORBIT_TTS_STREAM_MAX_DELAY_MS', 180, 10, 1000) / 1000)

    def tokenize(self, text, *, language=None):
        # Non-streaming callers already have all the text; retain their wording.
        return [text] if text.strip() else []

    def stream(self, *, language=None):
        return StreamingPhraseStream(self)


class StreamingPhraseStream(SentenceStream):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.buffer = ''
        self.first = True
        self.segment_id = uuid4().hex
        self.timer = None
        self.due = False

    def _cancel_timer(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def _emit(self, end):
        text, self.buffer = self.buffer[:end].strip(), self.buffer[end:]
        if text:
            self._event_ch.send_nowait(TokenData(token=text, segment_id=self.segment_id))
            self.first = False

    def _drain(self, *, timed=False):
        emitted = False
        while self.buffer:
            boundaries = list(re.finditer(r'\s+', self.buffer))
            if not boundaries:
                break
            target = self.settings.first_chars if self.first else self.settings.chunk_chars
            end = next((boundary.end() for boundary in boundaries
                        if boundary.start() >= target
                        or re.search(r'[.!?,;:][\"\x27”’)]*$', self.buffer[:boundary.start()])), None)
            if end is None and timed:
                end = boundaries[-1].end()
            if end is None:
                break
            self._emit(end)
            emitted = True
        return emitted

    def _on_timer(self):
        self.timer = None
        if not self.closed:
            self.due = not self._drain(timed=True)

    def push_text(self, text):
        self._check_not_closed()
        self.buffer += text
        # Keep the original deadline when more small LLM deltas arrive; otherwise
        # a steady token stream could postpone speech until the whole reply ends.
        if self._drain(timed=self.due):
            self._cancel_timer()
            self.due = False
        if self.buffer and not self.timer and not self.due:
            self.timer = asyncio.get_running_loop().call_later(self.settings.max_delay, self._on_timer)

    def flush(self):
        self._check_not_closed()
        self._cancel_timer()
        self._drain()
        if self.buffer:
            self._emit(len(self.buffer))
        self.due = False
        self.segment_id = uuid4().hex

    def end_input(self):
        self.flush()
        self._event_ch.close()

    async def aclose(self):
        self._cancel_timer()
        self.buffer = ''
        self._event_ch.close()
