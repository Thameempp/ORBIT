# Interruption and response continuation

The existing ElevenLabs STT → configured direct LLM → Cartesia TTS pipeline and Twilio/SIP
routing are unchanged. `SpeechSettings.turn_handling()` explicitly selects `vad`
interruption mode, using local CPU Silero VAD and the existing foreground filter.
The remote LiveKit adaptive model is not used, including in Cloud/dev mode.
The minimum is 250 ms, without waiting for a transcript word; false interruptions
resume automatically after 1.5 seconds. VAD detects speech rather than semantic
backchannels, so spoken acknowledgments can interrupt; the local noise gate
helps reject quieter background sound.

LiveKit stops/clears TTS and commits its playback-trimmed assistant transcript.
`voice/continuation.py` separately captures the generated draft, heard prefix,
originating request and recent context/tool results. Unplayed draft words never
appear as spoken assistant history. No competing `say()`/`generate_reply()` is
scheduled by the continuation controller.

For a real interruption, the normal LLM response answers the latest request
first. The `resolve_response_continuation` tool records a semantic decision:

- `resume`: continue only relevant unfinished content, using existing results.
- `discard`: forget obsolete content after a topic change or cancellation.
- `wait`: retain the pending explanation without continuing it yet.

A standalone “continue”, “go on”, or “keep going” resumes pending content directly.
Standalone stop/cancel/goodbye phrases clear it locally. Explicit pause phrases
cannot accidentally resume even if the model calls the resume tool. A stop phrase
quoted inside a question does not trigger that local cancellation.

Continuation is another step of the same LiveKit speech handle, with tools
disabled (`tool_choice='none'`) and stray provider tool-call chunks stripped.
Completed operations are never replayed to finish an explanation. Google tools
use SDK in-flight duplicate rejection keyed by name and arguments. Mutating
operations share a reentrant write gate; an accepted HTTP/thread write finishes
before a conflicting write can start, even if its speech is cancelled. Stopping
speech cannot undo an external action already accepted by Google. Queued writes
that have not begun can be cancelled.

Nested interruptions retain ancestors and advance the heard boundary. Pending
content is consumed only after successful playback, not when the LLM finishes.
Stale tool results and shutdown cannot start a continuation. Up to six pending
responses are retained in memory with bounded context snapshots; this transient
draft state ends with the voice session. Ordinary transcript persistence and its
long-session retention policy continue separately. TTS alignment is the playback
boundary estimate; if punctuation/token alignment differs, the LLM receives both
draft and heard text instead of an invented exact offset. Relevance and natural
wording remain model decisions.

## Validation

From backend:

```sh
.venv/bin/python -m unittest tests.test_voice_continuation -v
.venv/bin/python -m unittest discover -s tests -q
```

Tests exercise the real SDK speech/LLM/tool/TTS lifecycle using offline sinks and
scripted chunks, including cancelling an actively streaming generation and
resuming after a clarification. State tests cover nested interruptions,
stop/topic change/pause/continue, false interruption recovery, playback failures,
late/stale callbacks and tool guards. These tests place no telephone calls or
Google writes. Direct provider smoke checks use synthetic text only. Acoustic
classification quality still needs checking with the actual microphone/handset.

Restart the voice worker to load the change. For a manual check, ask for a
multi-step explanation, interrupt with a related question, and then try “stop”,
a new topic, “wait”, and “continue”. There should be no duplicate explanation
prefix or repeated Google action.

Interruption detection incurs no LiveKit adaptive inference usage. The selected LLM still
makes relevance decisions within the existing response/tool flow using its
direct API key. Normal STT/TTS, LiveKit audio/SIP transport and Twilio usage still
apply. No additional classifier or AI provider was introduced for detection.
