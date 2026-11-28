# Foreground voice input

## Push to talk in the browser

The home page uses push-to-talk directly, with a plain instruction near the
bottom instead of input-mode buttons. Hold **Space** while speaking and release
it to mute. Holding Space
can start a connection; if microphone permission or connection takes time,
releasing it first keeps the microphone muted when the connection completes.
On touch screens, hold the globe to talk and release it to mute. A mouse click
on the globe still connects or ends the session. The separate workspace voice
dialog retains its ordinary microphone mute/unmute controls.

Space in text fields and ordinary buttons keeps its normal behavior. Losing
window focus, hiding the tab, reconnecting, opening Sessions or ending the
conversation releases push-to-talk. Reconnection stays muted until a fresh hold.
The microphone track is silenced immediately on release; SDK mute/unmute calls
are serialized so a late unmute cannot leave it enabled. The existing microphone
is reused and the room stays connected, so Orbit's reply audio keeps playing.
This is a browser input control; it does not change telephone calls or the
STT/LLM/TTS providers. Normal connected-session/provider charges can still apply.

On End, the microphone is silenced immediately. Pending publication and SDK
mute/unmute operations settle before the peer connection closes; the physical
track is stopped and the server session deleted afterward. A rapid new attempt
waits for that cleanup. Late session credentials are deleted without restoring
old conversation state, and a cancelled connection never publishes microphone
audio. Publication and microphone activation require a connected room.

## Microphone processing

Orbit no longer applies browser noise suppression, LiveKit noise cancellation,
a local RMS/noise-ratio gate, or background-speaker transcript rejection.
The room audio input goes directly to the existing VAD and STT pipeline without
Orbit replacing quieter frames with silence or adding look-behind buffering.

Browser capture requests mono audio with `noiseSuppression: false` and
`autoGainControl: true`, so ordinary microphone gain can help quieter speech.
Echo cancellation stays enabled to reduce Orbit's own playback feeding back into
the microphone. Browsers and operating systems may still apply device processing.
Server automatic gain stays disabled to avoid applying a second gain stage.

Local Silero VAD still detects speech and interruptions; ElevenLabs still detects
turn endings. Push-to-talk continues to mute immediately on release and requires
a held Space key (or a touch hold on the globe) on the home page. The workspace
voice dialog continues to listen until its microphone is muted.

The former `ORBIT_FOREGROUND_*` settings and filter implementation have been
removed. Restart the voice worker, refresh the page and reconnect the microphone
to apply the updated capture constraints. No paid voice-isolation model is used.

## Speech-provider failures

An ElevenLabs `quota_exceeded` error stops speech recognition even if the mic
capture and audio publication are working. Keep ElevenLabs configured and add
quota or update `ELEVEN_API_KEY` with a key that has available STT quota. Restart
the voice worker and reconnect after updating the key. Home input still uses
hold-Space/hold-globe push-to-talk.

The worker reports quota/auth failures to the browser with a fixed, actionable
message. If the room closes before its reliable error packet arrives, the page
reads the authenticated voice-session status endpoint. That endpoint exposes
only sanitized failure codes/messages with no provider payload or speech text.
Operational error metadata expires after one hour and survives short-transcript
cleanup. A late error from an old conversation cannot replace a newer session's UI.
