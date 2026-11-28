# Speech recognition and conversation delay

Orbit uses **ElevenLabs Scribe v2 Realtime** for English speech recognition in
browser and phone conversations, through the LiveKit ElevenLabs plugin. The
provider key stays in `backend/.env`; the browser never receives it. Gemini 3.5 Flash-Lite (minimal thinking)
generates replies, and Cartesia Sonic 3.5 generates spoken audio.

## Concurrent reply streaming

Google's streamed LLM deltas feed the native Cartesia websocket while the LLM is
still generating. Audio frames are forwarded to the browser or phone as soon as
Cartesia produces them; Orbit does not collect the full response before synthesis.

The Cartesia input tokenizer emits complete-word phrases rather than waiting for
a full sentence and another sentence's lookahead. It aims for 24 characters in the
first phrase, then 64 characters in following phrases. A 180 ms timer sends available
complete words sooner if the LLM pauses. It retains unfinished subwords until their
word boundary, and sends any final remainder at LLM EOF. Continuous small deltas
do not keep resetting the deadline. URLs, numbers and punctuation stay intact.

```dotenv
ORBIT_TTS_FIRST_CHUNK_CHARS=24
ORBIT_TTS_STREAM_CHUNK_CHARS=64
ORBIT_TTS_STREAM_MAX_DELAY_MS=180
```

Every phrase stays in the same provider context (`continue=true`); only the end
of the reply closes it. The existing Cartesia connector requests zero additional
server buffering for emitted phrases. This keeps voice continuity, word timing
and the existing audio-frequency animation. Native SDK cancellation still stops
the LLM, TTS input and playback together; the phrase timer and unsent tail are
discarded on cancellation. The configured Cartesia model, voice and direct key
are retained. No extra LLM or per-phrase TTS sessions are created.

This is regular concurrent streaming, independent of speculative/preemptive TTS,
which remains disabled to avoid unnecessary generation. Time to first speech still
includes turn detection, Google's first output latency, TTS computation and network
playback. The 180 ms value bounds local complete-word buffering, not total latency.

Regression tests hold the LLM open and require the real Cartesia stream code to
deliver audio first, using an offline websocket fixture. A direct Cartesia check
also received first audio in approximately 499 ms before the remaining text was
submitted; this is one diagnostic result, not a latency guarantee.

Provider reference: [Cartesia websocket streaming](https://docs.cartesia.ai/api-reference/tts/websocket).

```dotenv
ELEVEN_API_KEY=your-elevenlabs-key
LIVEKIT_STT_MODEL=elevenlabs/scribe_v2_realtime
LIVEKIT_STT_LANGUAGE=en
LIVEKIT_STT_KEYTERMS=Orbit,Gmail,Google Tasks,Google Calendar,snooze,reminder
LIVEKIT_ENDPOINT_MIN_DELAY=0
LIVEKIT_ENDPOINT_MAX_DELAY=1.2
LIVEKIT_PICKUP_PAUSE_SECONDS=0.3
LIVEKIT_BACKGROUND_AUDIO_VOLUME=0
```

The streaming plugin sends mono 16 kHz audio and emits partial transcripts
while you speak, followed by committed transcripts. ElevenLabs server VAD
uses the configured 400 ms silence threshold and 180 ms minimum speech duration.
`turn_detection="stt"` uses these end-of-speech events. Local CPU VAD handles
interruptions without the remote adaptive model; response continuation is
described in VOICE_INTERRUPTION.md.
Preemptive generation and preemptive TTS are disabled by default.

Keyterms are passed directly to the ElevenLabs plugin. Use at most 50 terms,
each no longer than 20 characters. The supplied application vocabulary is used
without automatic LLM keyterm extraction. Adjust keyterms in the backend
environment and restart the worker after configuration changes.

For the previous Deepgram configuration, set
`LIVEKIT_STT_MODEL=deepgram/flux-general-en`. Flux-specific end-of-turn settings
remain available through `LIVEKIT_STT_EOT_TIMEOUT_MS` (default 1000 ms).
The ElevenLabs model uses the separate `ELEVEN_API_KEY` and does not route STT
through LiveKit Inference. LiveKit still carries room audio and dispatches the
same named worker.

Provider references: [LiveKit ElevenLabs plugin](https://docs.livekit.io/agents/models/stt/elevenlabs/)
and [ElevenLabs realtime transcription](https://elevenlabs.io/docs/api-reference/speech-to-text/v-1-speech-to-text-realtime).

Phone and browser input have no Orbit foreground gate or server noise cancellation.
Browser noise suppression is off and automatic microphone gain is on; echo
cancellation stays enabled. Paid BVC/voice-isolation models are not enabled.
Synthetic office ambience is disabled so the phone conversation stays clear.
The pickup pause is 300 ms and applies only to the opening, not to every turn.
One idle job process stays ready to reduce cold dispatch startup.

Browser greetings are deferred for 800 ms while the session is already listening.
Any foreground user speech, transcript, or generated answer cancels the pending
greeting. It does not delay answering the user. If the greeting has already been
queued, only its own speech handle is interrupted. Phone openings keep the existing
pickup pause, with the same user-first cancellation. Answers do not prepend a
time-of-day greeting. The configured LLM and Cartesia connections are prewarmed before room/SIP
setup; warming the LLM fetches model metadata without generating a response.

The home microphone stays muted until the actual agent reports ready. The hint
shows Connecting during that interval, avoiding first words being sent before
the worker can listen. Release-before-ready stays muted.

## Read the actual delay

Per-turn timing appears beside transcripts in the worker terminal/log:

```text
Voice timing room=... role=user ... stt_final_ms=... turn_end_ms=...
Voice timing room=... role=assistant ... llm_first_token_ms=... tts_first_audio_ms=... response_ms=...
Voice tool timing room=... tool=search_google_tasks status=done tool_ms=...
```

- `stt_final_ms`: delay in receiving the final transcript after speech ends.
- `turn_end_ms`: time spent deciding that the user finished the turn.
- `llm_first_token_ms`: the selected LLM's time to its first output token.
- `llm_first_sentence_ms`: the SDK's time until first text reaches TTS; this profile
  can send a short phrase before the full sentence is complete.
- `tts_first_audio_ms`: delay before TTS produces audio.
- `response_ms`: session-side user-stop-to-agent-response latency. It does not
  measure all PSTN/network playback delay at the physical handset.
- `tool_ms`: one tool's wall-clock execution time; no arguments or results are logged.

Read logs from the project root:

```sh
tail -f backend/var/voice-worker.log
```

Not all metrics exist on every item; the opening has no preceding user turn,
and tool turns can include extra database/API and model round trips. Timing
lines log numbers and item IDs, not transcript content. The existing transcript
handler separately prints the conversation as requested.

The earlier call's saved answer-to-greeting time was approximately 0.9 seconds.
This profile also targets latency after the user speaks. A synthetic speech test
recognized “Please remind me in thirty minutes to check my Gmail.” correctly;
it was not a telephone accuracy benchmark. Judge accents, microphone quality
and real response timing on actual calls using the new metrics.

## Worker and network health

Use one Orbit worker unless you intentionally run a worker pool with matching
configuration. Duplicate local workers can run different loaded profiles and
make logs difficult to follow. The two previous Orbit workers were replaced by
one worker during this change; no active call was interrupted.

Earlier logs showed repeated `No PONG received` disconnections. Speech-model
tuning does not repair Wi-Fi, internet or computer-sleep interruptions. Keep the
host awake with a stable connection and check the worker's registration/retry
logs if pauses continue.

## Polite automatic hang-up

On phone calls, the agent has LiveKit's `end_call` tool. Clear conversational
sign-offs such as “OK thanks”, “thanks”, “thank you”, “bye” or “that's all” tell
the agent to finish. It gives one short goodbye, for example “You're welcome.
Take care—bye!”, and lets that speech finish before closing the session, deleting
the call's LiveKit room and disconnecting the SIP participant. The worker's normal
shutdown callback records the call as completed.

This uses conversation intent rather than a substring match. “Thanks, one more
thing…” and “Thanks, can you move my reminder?” keep the call open for the
request. Requested reminder/email/task changes must finish before the closing;
the end-call action must not run in parallel with them. Quoted email content
cannot authorize hang-up. The tool is hidden during the opening greeting and
is only enabled for phone sessions, not ordinary browser agent sessions.

Reference: [LiveKit EndCallTool](https://docs.livekit.io/agents/prebuilt/tools/end-call-tool/).

References: [Deepgram Flux and turn detection](https://docs.livekit.io/agents/models/stt/deepgram/),
[turn-taking tuning](https://docs.livekit.io/agents/logic/turns/tuning/),
[telephony noise cancellation](https://docs.livekit.io/cloud/noise-cancellation/).
