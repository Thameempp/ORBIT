# Friendly greetings and background sound

User speech takes priority over the opening. In the browser, Orbit waits up to
800 ms before greeting an idle user; that wait runs separately and never blocks
an answer. Foreground speech, partial/final text or the first generated reply
permanently suppresses that connection's pending greeting. If the greeting was
already queued, its own speech handle is cancelled without interrupting the new
answer. Time-of-day introductions are not prepended to user-first answers.

Greeting state belongs to the saved conversation, rather than each connection.
Orbit greets once at the beginning when the user is idle. Normal turns, tool
follow-ups, interrupted-response continuations, quick microphone reconnects and
page reloads do not repeat the opening. A user-first question gets a direct
answer; a first-turn hello can get a brief hello back.

After **15 minutes without conversation activity**, returning to the same
conversation permits one short welcome back. A reconnect uses “Hey, welcome
back. What would you like to pick up?”; a new user turn can incorporate a brief
welcome into its answer. No timer wakes Orbit merely to greet an absent user.
New session resets this state. The backend stores only a last-engagement
timestamp for short sessions; their transcript retention rules are unchanged.
Claims are atomic, so two connecting workers cannot both greet for one return.

Each model request carries a current-turn greeting policy. A streaming prefix
guard removes unsolicited repeated greetings/introductions before TTS and
conversation history see them. Normal answers stream immediately; only a
possible opening prefix is briefly buffered. Explicit requests to read, quote,
draft, translate or introduce Orbit preserve the requested words.

Orbit greets the user for their configured local time: morning (05:00–11:59),
afternoon (12:00–16:59), evening (17:00–21:59), or a relaxed nighttime opening.
It uses `ORBIT_VOICE_TIMEZONE`, otherwise `GOOGLE_TIMEZONE`, otherwise
`Asia/Kolkata`. Merely having saved messages does not cause another greeting.
Notification calls still ask whether now is a good time before reading
any task or mail details. Explicit custom call greetings are preserved.

Greetings are generated locally and sent straight to Cartesia, avoiding an extra
LLM startup request or a delay to analyse the surroundings.

For the first 45 seconds, a local observer can check the existing selected
participant's audio for sustained background sound. It does not open another
microphone, call an audio-classification API, save audio, or transcribe bystanders.
It requires at least four seconds of observed quiet conversation time, including
three seconds of sound above the threshold with at least 70% coverage. Foreground
speech, Orbit's speech, and recent transcription activity reset the observation.

If persistent sound is detected, Orbit asks once, during a listening gap:

> I'm picking up a bit of background sound. Would you like me to keep things brief?

The question is interruptible and saved in the normal conversation transcript.
The observer then closes. It also closes after its observation deadline or when
the call ends. This is a conservative signal-level heuristic, not crowd or speaker
identification. Browser noise suppression and telephone processing can hide
background audio; in that case Orbit continues normally. It never claims to know
where the user is or who is nearby.

Optional backend/.env controls:

```dotenv
ORBIT_VOICE_TIMEZONE=Asia/Kolkata
ORBIT_GREETING_IDLE_SECONDS=900
ORBIT_AMBIENT_CHECK_IN=true
ORBIT_AMBIENT_RMS_THRESHOLD=0.018
ORBIT_AMBIENT_OBSERVE_SECONDS=45
```

A higher RMS threshold makes the check less sensitive. Set the check-in to false
to disable ambient observation. The existing STT, local VAD and interruption
settings continue to control the conversation itself.
