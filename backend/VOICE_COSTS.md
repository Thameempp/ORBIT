# Voice routing and credit controls

Orbit can run as an orchestrator: the local voice worker coordinates Google
Gemini, ElevenLabs STT, and Cartesia TTS directly. LiveKit still handles WebRTC
audio, rooms and SIP. Direct AI billing does not remove LiveKit transport/SIP
usage or Twilio charges; provider charges move to the provider accounts.

## Activate direct providers

In backend/.env, keep all existing LiveKit credentials for transport and add:

```dotenv
ORBIT_AI_ROUTING=direct
GOOGLE_API_KEY=your_google_ai_studio_key
CARTESIA_API_KEY=your_cartesia_key
ELEVEN_API_KEY=your_elevenlabs_key
ORBIT_TTS_PROVIDER=cartesia
LIVEKIT_LLM_MODEL=google/gemini-3.5-flash-lite
CARTESIA_TTS_MODEL=sonic-3.5
```

The Cartesia voice ID defaults to Orbit's current voice. For the optional
ElevenLabs TTS alternative, set `ORBIT_TTS_PROVIDER=elevenlabs`,
`ELEVEN_TTS_MODEL=eleven_flash_v2_5`, and your desired `ELEVEN_TTS_VOICE_ID`.
This changes the voice and shares the ElevenLabs account's allowance with STT.
Cartesia's key is then unnecessary. Google OAuth credentials for Gmail/Calendar
are separate from the LLM provider key and cannot replace it.

Gemini 3.5 Flash-Lite streams directly through the Google Gemini plugin using
`GOOGLE_API_KEY` (or `GEMINI_API_KEY`). Thinking is set to `minimal` for voice
latency; response limits, history pruning, tool safeguards and interruption
continuation remain active. There is no Z.ai or managed LLM route.

The log name `livekit.plugins.google.llm.LLM` identifies the local Google API
connector, not LiveKit-hosted inference. Both primary and fallback Gemini models
receive your explicit Google API key. Missing keys fail startup; LiveKit API
credentials cannot substitute for that key. The worker logs
`LLM routing=direct endpoint=https://generativelanguage.googleapis.com provider=google ... managed_inference=disabled` when creating
the LLM clients, without printing credentials.

LLM completion requests explicitly target `https://generativelanguage.googleapis.com/v1beta`.
Custom non-Google `GOOGLE_GEMINI_BASE_URL` overrides are rejected. Both primary and
fallback use only the supplied Google key; a LiveKit transport key cannot replace it.
The worker rereads Google keys from `backend/.env` before each new session, so a
rotated key is picked up even by a process that inherited an older key.

LiveKit Cloud session recording is explicitly disabled before provider creation
and again at session start: no Cloud audio recording, transcript/history upload,
LLM trace export or log upload. LiveKit still transports room audio and live
caption/activity packets. Orbit's local SQLite memory and terminal transcription
continue to work.

### Free-tier model choice (checked November 5, 2026)

Keep **Gemini 3.5 Flash-Lite** as the primary and **Gemini 3.1 Flash-Lite** as the
fallback. Google documents both as low-latency models with function calling and
free-tier input/output tokens. These are suitable for Orbit's STT → text LLM → TTS
pipeline; an audio-generating Live API model is not needed. Minimal thinking,
streaming, bounded history and concise output reduce response time and token use.

Sources: [3.5 model](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[3.1 model](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite),
[pricing](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite).

Free-tier availability is conditional on the Google project's tier and limits.
Selecting a model with a free tier does not make requests from a paid project free;
check your project's tier and active limits in Google AI Studio. No billing settings
are changed by Orbit. Google's [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)
and shared service capacity still apply, so free usage does not guarantee latency
or prevent 503 responses. STT, TTS and transport retain their separate usage.

If the primary Gemini model is overloaded, Orbit tries the configured direct
Gemini fallback once and keeps the working model for that voice session. The
default fallback is Gemini 3.1 Flash-Lite, using the same Google key. There are
no unused background recovery completions. A new voice session tries the primary
again. Both models use minimal thinking; fallback tokens are billed by Google.

```dotenv
ORBIT_LLM_FALLBACK_MODELS=google/gemini-3.1-flash-lite
ORBIT_LLM_ATTEMPT_TIMEOUT_SECONDS=5
```

The timeout bounds the wait for first usable text/tool output locally. Google's
HTTP deadline stays at least 10 seconds; a healthy streamed answer can continue
beyond the first-response window. Each model is tried once, without stacked
Google SDK, LiveKit stream or voice-session retry loops. Once text or a tool call
has been emitted, Orbit never restarts that generation on another model. Already
completed tool results remain in the input context, without re-executing actions.
An imported-history signature marker is used only for completed tool calls the
new model instance did not generate.

If all configured models are unavailable, the request fails after the bounded
attempts. Failover cannot guarantee availability during a Google-wide outage.

Only direct mode is supported. `ORBIT_AI_ROUTING=livekit` is rejected.
Missing keys stop voice startup, and browser session creation returns a clear
configuration error before creating a room. STT, LLM and TTS never fall back to
LiveKit Inference. Restart the API and voice worker after changing keys.

Check configuration without generating speech, using LLM tokens or placing calls:

```sh
cd backend
.venv/bin/python -m integration.voice_setup
ORBIT_AI_ROUTING=direct .venv/bin/python -m integration.voice_setup
```

The check reports missing key names, not their contents. It does not verify
credit balance, key validity, model access or live audio quality.

## Budget defaults

| Setting | Default | Purpose |
| --- | --- | --- |
| ORBIT_LLM_HISTORY_ITEMS | 24 | Target number of recent prompt items |
| ORBIT_LLM_HISTORY_CHARS | 12000 | Target history characters, excluding instructions |
| ORBIT_MEMORY_RESTORE_MESSAGES | 16 | Recent saved messages loaded on reconnect |
| ORBIT_LLM_MAX_OUTPUT_TOKENS | 1024 | Per-response output ceiling |
| ORBIT_PREEMPTIVE_GENERATION | false | Wait for the end of the turn before LLM generation |
| ORBIT_STT_USE_KEYTERMS | false | Disable optional paid STT keyword biasing |
| ORBIT_VAD_THRESHOLD | 0.6 | More conservative local speech detection |
| ORBIT_VAD_MIN_SPEECH_SECONDS | 0.18 | Ignore very short speech/noise bursts |
| ORBIT_VAD_MIN_SILENCE_SECONDS | 0.4 | Balance turn-end latency and natural pauses |

History is pruned at every LLM call, including tool follow-ups. Instructions and
the complete latest user/tool turn are preserved. That latest turn may exceed
the history target; arguments and tool results are never cut into invalid JSON.
Qualifying long-session transcripts remain in SQLite, and memory tools can
retrieve older research. See CONVERSATION_MEMORY.md for the retention thresholds.

Silero VAD runs locally on CPU and is preloaded once per worker process.
Interruptions explicitly use local CPU VAD with a 0.25-second minimum and native
false-interruption recovery. The remote adaptive model is disabled, avoiding
LiveKit adaptive inference usage. Response continuation still uses the existing
direct LLM pipeline. See [VOICE_INTERRUPTION.md](VOICE_INTERRUPTION.md).
Preemptive TTS is disabled. ElevenLabs
uses matching provider-side speech thresholds. More conservative VAD can miss
soft speech; lower ORBIT_VAD_THRESHOLD if needed.

Browser and server noise reduction and the local input gate have been removed.
Microphone capture, push-to-talk and echo-cancellation behavior are documented
in [VOICE_INPUT.md](VOICE_INPUT.md). Paid voice-isolation models are not used.

An open streaming STT session can still incur provider charges during silence.
These settings reduce false turns and speculative LLM/TTS work, rather than
claiming that local VAD eliminates streaming STT billing. End the browser voice
session while testing other features. No percentage savings are assumed.

Provider references:
[Gemini Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite),
[Cartesia plugin](https://docs.livekit.io/agents/models/tts/cartesia/),
[ElevenLabs STT](https://docs.livekit.io/agents/models/stt/elevenlabs/),
[local Silero VAD](https://docs.livekit.io/agents/logic/turns/vad/).
