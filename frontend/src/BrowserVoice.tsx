import { useEffect, useRef, useState } from "react";
import {
  createLocalAudioTrack,
  ConnectionState,
  Room,
  RoomEvent,
  Track,
  type LocalAudioTrack,
  type Participant,
} from "livekit-client";
import {
  BriefcaseBusiness,
  Headphones,
  History,
  Mic,
  MicOff,
  PhoneOff,
  Plus,
  Volume2,
} from "lucide-react";
import { api } from "./api";
import { Button, ErrorBox, Modal } from "./components";
import VoiceSphere from "./VoiceSphere";
import VoiceActivities from "./VoiceActivities";
import VoiceSessions from "./VoiceSessions";
import {
  ACTIVITY_TOPIC,
  applyVoiceActivity,
  readVoiceActivity,
  type VoiceActivity,
} from "./voice-activity";
import {
  createMicrophoneSignal,
  createPlaybackSignal,
  type MicrophoneSignal,
} from "./microphone-signal";
import { navigate } from "./hooks";
import { MicrophoneGate, spaceBelongsToControl } from "./microphone-gate";
import {
  CONTROL_TOPIC,
  INTERVIEW_TOPIC,
  readInterviewStatus,
  type InterviewStatus,
} from "./interview";

type Phase = "idle" | "connecting" | "connected" | "reconnecting" | "ended";
interface Credentials {
  session_id: string;
  url: string;
  token: string;
  max_duration_seconds: number;
  conversation_id?: string;
}
interface SavedConversation {
  conversation: { id: string; title: string } | null;
  messages: {
    id: number;
    role: "user" | "assistant";
    text: string;
    interrupted: boolean;
  }[];
  activities: VoiceActivity[];
}
interface Attempt {
  room: Room;
  mic?: LocalAudioTrack;
  signal?: MicrophoneSignal;
  playback?: { track: MediaStreamTrack; signal: MicrophoneSignal };
  sessionId?: string;
  stopped: boolean;
  abort: AbortController;
  timer?: ReturnType<typeof setTimeout>;
  agentReady: boolean;
  inputReady?: boolean;
  gate?: MicrophoneGate;
  publishing?: Promise<unknown>;
  published?: boolean;
  deleted?: boolean;
  inputNotice?: boolean;
  interviewNotice?: boolean;
  pendingInterview?: boolean;
}
interface Caption {
  id: string;
  speaker: string;
  text: string;
  final: boolean;
  interrupted?: boolean;
}

const VOICE_ERROR_TOPIC = "orbit.voice.error";
function providerFailure(value: unknown): string | undefined {
  if (!value || typeof value !== "object") return;
  const error = value as { code?: unknown; message?: unknown };
  if (
    typeof error.code !== "string" ||
    ![
      "stt_quota_exceeded",
      "stt_auth_error",
      "stt_unavailable",
      "tts_limit",
      "tts_auth_error",
      "tts_unavailable",
    ].includes(error.code)
  )
    return;
  if (
    typeof error.message === "string" &&
    error.message.trim() &&
    error.message.length <= 600
  )
    return error.message;
}

function HomeTranscript({ caption }: { caption?: Caption }) {
  const text = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (text.current) text.current.scrollTop = text.current.scrollHeight;
  }, [caption?.text]);
  if (!caption) return null;
  return (
    <div
      className="home-transcript"
      aria-label={
        caption.speaker === "Orbit"
          ? "Interview question"
          : "Your live transcription"
      }
    >
      <p ref={text} key={caption.id} aria-hidden="true">
        {caption.text.split(/(\s+)/).map((word, index) =>
          /^\s+$/.test(word) ? (
            word
          ) : (
            <span className="home-transcript-word" key={`${index}:${word}`}>
              {word}
            </span>
          ),
        )}
      </p>
      <span className="sr-only" aria-live="polite" aria-atomic="true">
        {caption.final ? caption.text : ""}
      </span>
    </div>
  );
}

function voiceError(error: unknown) {
  const name =
    error && typeof error === "object" && "name" in error
      ? String(error.name)
      : "";
  if (["NotAllowedError", "PermissionDeniedError"].includes(name))
    return "Microphone access was blocked. Allow microphone access for Orbit in your browser, then try again.";
  if (name === "NotFoundError")
    return "No microphone was found. Connect a microphone and try again.";
  if (name === "NotReadableError")
    return "Your microphone is unavailable. Check whether another app is using it.";
  return error instanceof Error
    ? error.message
    : "Could not connect to Orbit. Please try again.";
}

export default function BrowserVoice({
  close,
  presentation = "dialog",
}: {
  close: () => void;
  presentation?: "dialog" | "page";
}) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [agentState, setAgentState] = useState("initializing");
  const [muted, setMuted] = useState(false);
  const [muting, setMuting] = useState(false);
  const [inputMode, setInputMode] = useState<"push-to-talk" | "hands-free">(
    presentation === "page" ? "push-to-talk" : "hands-free",
  );
  const [interview, setInterview] = useState(false);
  const interviewRef = useRef(false);
  const [interviewStatus, setInterviewStatus] = useState<InterviewStatus>();
  const touchHoldClick = useRef(false);
  const [holding, setHolding] = useState(false);
  const inputModeRef = useRef(inputMode);
  const heldInputs = useRef(new Set<"space" | "pointer" | "button">());
  const handsFreeMuted = useRef(false);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [captions, setCaptions] = useState<Caption[]>([]);
  const [activities, setActivities] = useState<VoiceActivity[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [restoring, setRestoring] = useState(true);
  const [startingNew, setStartingNew] = useState(false);
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const [selectingSession, setSelectingSession] = useState<string>();
  const [visualError, setVisualError] = useState(false);
  const [playbackVisualError, setPlaybackVisualError] = useState(false);
  const microphoneSignal = useRef<MicrophoneSignal | null>(null);
  const playbackSignal = useRef<MicrophoneSignal | null>(null);
  const attempt = useRef<Attempt | null>(null);
  const closing = useRef<Promise<void> | null>(null);
  const audio = useRef<HTMLDivElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const followCaptions = useRef(true);
  const memoryEpoch = useRef(0);
  const holdHandlers = useRef({
    begin: beginHold,
    end: endHold,
    clear: clearHolds,
  });
  holdHandlers.current = { begin: beginHold, end: endHold, clear: clearHolds };

  useEffect(() => {
    const down = (event: KeyboardEvent) => {
      if (
        event.code !== "Space" ||
        inputModeRef.current !== "push-to-talk" ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey ||
        event.isComposing ||
        (spaceBelongsToControl(event.target) &&
          !(
            event.target instanceof Element &&
            event.target.closest(".voice-animation-button")
          )) ||
        event.defaultPrevented
      )
        return;
      event.preventDefault();
      if (!event.repeat) holdHandlers.current.begin("space");
    };
    const up = (event: KeyboardEvent) => {
      if (event.code === "Space" && heldInputs.current.has("space")) {
        event.preventDefault();
        holdHandlers.current.end("space");
      }
    };
    const clear = () => holdHandlers.current.clear();
    const pointerUp = () => holdHandlers.current.end("pointer");
    const visibility = () => {
      if (document.hidden) clear();
    };
    const focus = (event: FocusEvent) => {
      if (
        spaceBelongsToControl(event.target) &&
        !(
          event.target instanceof Element &&
          event.target.closest("[data-ptt-hold]")
        )
      )
        clear();
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", clear);
    window.addEventListener("pointerup", pointerUp);
    window.addEventListener("pointercancel", pointerUp);
    document.addEventListener("visibilitychange", visibility);
    document.addEventListener("focusin", focus);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", clear);
      window.removeEventListener("pointerup", pointerUp);
      window.removeEventListener("pointercancel", pointerUp);
      document.removeEventListener("visibilitychange", visibility);
      document.removeEventListener("focusin", focus);
    };
  }, []);

  function applyMicrophone(current = attempt.current) {
    if (!current || current.stopped || !current.gate) return Promise.resolve();
    const enabled =
      !!current.inputReady &&
      current.room.state === ConnectionState.Connected &&
      current.agentReady &&
      (inputModeRef.current === "push-to-talk"
        ? heldInputs.current.size > 0
        : !handsFreeMuted.current);
    return current.gate.setEnabled(enabled).catch((cause) => {
      if (!current.stopped) {
        heldInputs.current.clear();
        setHolding(false);
        handsFreeMuted.current = true;
        setError(new Error(voiceError(cause)));
      }
    });
  }

  async function sendControl(current: Attempt, value: object) {
    if (current.stopped || current.room.state !== ConnectionState.Connected)
      return;
    await current.room.localParticipant.publishData(
      new TextEncoder().encode(JSON.stringify(value)),
      {
        reliable: true,
        topic: CONTROL_TOPIC,
      },
    );
  }

  function notifyInput(current: Attempt, open: boolean) {
    if (
      !current.agentReady ||
      current.inputNotice === open ||
      current.room.state !== ConnectionState.Connected
    )
      return;
    current.inputNotice = open;
    void sendControl(current, { type: "input", open }).catch(() => {
      current.inputNotice = undefined;
    });
  }

  function listeningMode(mode: "push-to-talk" | "hands-free") {
    heldInputs.current.clear();
    setHolding(false);
    inputModeRef.current = mode;
    setInputMode(mode);
    handsFreeMuted.current = false;
    void applyMicrophone();
  }

  function toggleHandsFree() {
    const next =
      inputModeRef.current === "hands-free" ? "push-to-talk" : "hands-free";
    listeningMode(next);
    if (next === "hands-free" && (!attempt.current || attempt.current.stopped))
      void start();
  }

  function syncInterview(current: Attempt) {
    if (
      !current.agentReady ||
      current.interviewNotice === interviewRef.current ||
      current.stopped
    )
      return;
    const enabled = interviewRef.current;
    current.interviewNotice = enabled;
    current.pendingInterview = enabled;
    void sendControl(current, { type: "interview", enabled }).catch(() => {
      current.interviewNotice = undefined;
      current.pendingInterview = undefined;
      if (!current.stopped)
        setError(
          new Error(
            "Could not change interview mode. Try the Interview button again.",
          ),
        );
    });
  }

  function toggleInterview() {
    const enabled = !interviewRef.current;
    interviewRef.current = enabled;
    setInterview(enabled);
    setInterviewStatus(undefined);
    if (enabled) listeningMode("hands-free");
    const current = attempt.current;
    if (!current || current.stopped) {
      if (enabled) void start();
    } else syncInterview(current);
  }

  function beginHold(source: "space" | "pointer" | "button") {
    if (
      inputModeRef.current !== "push-to-talk" ||
      restoring ||
      startingNew ||
      selectingSession ||
      sessionsOpen ||
      phase === "reconnecting"
    )
      return;
    if (heldInputs.current.has(source)) return;
    heldInputs.current.add(source);
    setHolding(true);
    if (!attempt.current || attempt.current.stopped) void start();
    else void applyMicrophone();
  }
  function endHold(source: "space" | "pointer" | "button") {
    if (!heldInputs.current.delete(source)) return;
    setHolding(heldInputs.current.size > 0);
    void applyMicrophone();
  }
  function clearHolds() {
    heldInputs.current.clear();
    setHolding(false);
    if (inputModeRef.current === "push-to-talk") void applyMicrophone();
  }

  useEffect(() => {
    const abort = new AbortController();
    const epoch = memoryEpoch.current;
    api<SavedConversation>("/voice/conversations/current", {
      signal: abort.signal,
    })
      .then((saved) => {
        if (abort.signal.aborted || memoryEpoch.current !== epoch) return;
        restoreConversation(saved);
      })
      .catch((error) => {
        if (!abort.signal.aborted && memoryEpoch.current === epoch)
          setError(error);
      })
      .finally(() => {
        if (!abort.signal.aborted && memoryEpoch.current === epoch)
          setRestoring(false);
      });
    return () => abort.abort();
  }, []);

  function restoreConversation(saved: SavedConversation) {
    setConversationId(saved.conversation?.id);
    setActivities(
      (saved.activities || [])
        .map((item) =>
          readVoiceActivity(new TextEncoder().encode(JSON.stringify(item))),
        )
        .filter((item): item is VoiceActivity => !!item),
    );
    setCaptions(
      (saved.messages || []).map((message) => ({
        id: `saved:${message.id}`,
        speaker: message.role === "user" ? "You" : "Orbit",
        text: message.text,
        final: true,
        interrupted: message.interrupted,
      })),
    );
  }

  async function selectSession(id: string) {
    if (restoring || startingNew || selectingSession) return;
    setSelectingSession(id);
    try {
      const saved = await api<SavedConversation>(
        `/voice/conversations/${id}/activate`,
        { method: "POST", body: "{}" },
      );
      if (saved.conversation?.id !== id)
        throw new Error("Could not open that saved conversation.");
      memoryEpoch.current++;
      release(attempt.current);
      restoreConversation(saved);
      setError(null);
      setPhase("idle");
      setAgentState("initializing");
      setSessionsOpen(false);
    } finally {
      setSelectingSession(undefined);
    }
  }

  function deleteSession(current: Attempt) {
    if (!current.sessionId || current.deleted) return;
    current.deleted = true;
    void api(`/voice/sessions/${current.sessionId}`, {
      method: "DELETE",
      keepalive: true,
    }).catch(() => {});
  }

  function release(current: Attempt | null) {
    if (!current || current.stopped) return;
    current.stopped = true;
    current.inputReady = false;
    heldInputs.current.clear();
    setHolding(false);
    const drained = current.gate?.close();
    if (current.mic) current.mic.mediaStreamTrack.enabled = false;
    current.abort.abort();
    clearTimeout(current.timer);
    current.signal?.close();
    current.playback?.signal.close();
    if (playbackSignal.current === current.playback?.signal)
      playbackSignal.current = null;
    if (microphoneSignal.current === current.signal)
      microphoneSignal.current = null;
    current.room.unregisterTextStreamHandler("lk.transcription");
    current.room.removeAllListeners();
    for (const element of Array.from(audio.current?.children ?? [])) {
      if (element instanceof HTMLMediaElement) {
        element.muted = true;
        element.srcObject = null;
      }
    }
    audio.current?.replaceChildren();
    // Stopping a published mic can itself request SDP renegotiation. Drain
    // publish/unmute first, close the peer connection, then stop the device.
    // Keep the server room alive until local negotiation has been released.
    const finish = async () => {
      try {
        if (current.publishing || drained)
          await Promise.allSettled([
            current.publishing ?? Promise.resolve(),
            drained ?? Promise.resolve(),
          ]);
        await current.room.disconnect();
      } catch {
        // The server may already have closed the room.
      } finally {
        current.mic?.stop();
        deleteSession(current);
      }
    };
    const pendingClose = Promise.allSettled([closing.current, finish()]).then(
      () => {},
    );
    closing.current = pendingClose;
    void pendingClose.then(() => {
      if (closing.current === pendingClose) closing.current = null;
    });
  }
  useEffect(() => {
    const unload = () => release(attempt.current);
    window.addEventListener("pagehide", unload);
    return () => {
      window.removeEventListener("pagehide", unload);
      release(attempt.current);
    };
  }, []);
  useEffect(() => {
    if (log.current && followCaptions.current)
      log.current.scrollTop = log.current.scrollHeight;
  }, [captions]);
  useEffect(() => {
    if (phase === "ended")
      setActivities((previous) =>
        previous.some((item) => item.status === "running")
          ? previous.map((item) =>
              item.status === "running"
                ? { ...item, status: "uncertain", finished_at: Date.now() }
                : item,
            )
          : previous,
      );
  }, [phase]);

  function analyseMicrophone(current: Attempt) {
    current.signal?.close();
    current.signal = undefined;
    microphoneSignal.current = null;
    if (!current.mic?.mediaStreamTrack || current.stopped) return;
    try {
      current.signal = createMicrophoneSignal(current.mic.mediaStreamTrack);
      microphoneSignal.current = current.signal;
      setVisualError(false);
    } catch {
      setVisualError(true);
    }
  }
  function end() {
    release(attempt.current);
    setPhase("ended");
  }
  async function newSession() {
    if (startingNew || restoring || selectingSession) return;
    release(attempt.current);
    setPhase("ended");
    setStartingNew(true);
    setError(null);
    memoryEpoch.current++;
    try {
      const saved = await api<SavedConversation>("/voice/conversations", {
        method: "POST",
        body: "{}",
      });
      if (!saved.conversation?.id)
        throw new Error("Could not create a saved conversation.");
      setConversationId(saved.conversation.id);
      setActivities([]);
      setCaptions([]);
      setPhase("idle");
      setAgentState("initializing");
    } catch (error) {
      setError(
        error instanceof Error
          ? error
          : new Error("Could not start a new conversation."),
      );
    } finally {
      setStartingNew(false);
    }
  }
  async function start() {
    if (restoring || startingNew || selectingSession) return;
    if (attempt.current && !attempt.current.stopped) return;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      setError(
        new Error(
          "Microphone access requires HTTPS or localhost. Open Orbit at http://127.0.0.1:8001 on this computer, or use HTTPS.",
        ),
      );
      return;
    }
    setError(null);
    setCaptions([]);
    followCaptions.current = true;
    handsFreeMuted.current = false;
    setMuted(inputModeRef.current === "push-to-talk");
    setSoundBlocked(false);
    setPlaybackVisualError(false);
    setPhase("connecting");
    setAgentState("initializing");
    const current: Attempt = {
      room: new Room({ adaptiveStream: true, dynacast: true }),
      stopped: false,
      abort: new AbortController(),
      agentReady: false,
      interviewNotice: interviewRef.current,
    };
    attempt.current = current;
    const room = current.room;
    room.on(RoomEvent.DataReceived, (payload, participant, _kind, topic) => {
      if (current.stopped || !participant?.isAgent) return;
      if (topic === INTERVIEW_TOPIC) {
        const state = readInterviewStatus(payload);
        if (
          !state ||
          (current.pendingInterview !== undefined &&
            current.pendingInterview !== state.enabled)
        )
          return;
        current.pendingInterview = undefined;
        current.interviewNotice = state.enabled;
        interviewRef.current = state.enabled;
        setInterview(state.enabled);
        setInterviewStatus(state);
        return;
      }
      if (topic === VOICE_ERROR_TOPIC) {
        try {
          if (payload.byteLength > 2048) return;
          const message = providerFailure(
            JSON.parse(new TextDecoder().decode(payload)),
          );
          if (message) fail(message);
        } catch {
          /* Ignore malformed peer data. */
        }
        return;
      }
      if (topic !== ACTIVITY_TOPIC) return;
      const event = readVoiceActivity(payload);
      if (event)
        setActivities((previous) =>
          current.stopped ? previous : applyVoiceActivity(previous, event),
        );
    });
    const fail = (message: string) => {
      if (current.stopped) return;
      release(current);
      setPhase("ended");
      setError(new Error(message));
    };
    const disconnected = () => {
      if (current.stopped) return;
      const epoch = memoryEpoch.current;
      release(current);
      setPhase("ended");
      // A quota/auth failure can close the room before its data packet arrives.
      // Fetch only sanitized metadata; ignore replies belonging to an old UI session.
      if (current.sessionId)
        void api<{ error?: unknown }>(`/voice/sessions/${current.sessionId}`)
          .then((status) => {
            if (attempt.current !== current || memoryEpoch.current !== epoch)
              return;
            const message = providerFailure(status.error);
            if (message) setError(new Error(message));
          })
          .catch(() => {});
    };
    const updateAgent = (participant: Participant) => {
      if (current.stopped || !participant.isAgent) return;
      const state = participant.attributes["lk.agent.state"] || "initializing";
      setAgentState(state);
      current.agentReady = ["listening", "thinking", "speaking"].includes(
        state,
      );
      if (current.agentReady) {
        clearTimeout(current.timer);
      }
      void applyMicrophone(current);
      syncInterview(current);
    };
    room.on(RoomEvent.ParticipantConnected, updateAgent);
    room.on(RoomEvent.ParticipantAttributesChanged, (_, participant) =>
      updateAgent(participant),
    );
    room.on(RoomEvent.ParticipantDisconnected, (participant) => {
      if (participant.isAgent) disconnected();
    });
    room.on(RoomEvent.TrackSubscribed, (track, _publication, participant) => {
      if (
        !current.stopped &&
        participant.isAgent &&
        track.kind === Track.Kind.Audio
      ) {
        const element = track.attach();
        audio.current?.appendChild(element);
        current.playback?.signal.close();
        current.playback = undefined;
        playbackSignal.current = null;
        try {
          const signal = createPlaybackSignal(
            track.mediaStreamTrack,
            () =>
              room.canPlaybackAudio &&
              !element.paused &&
              !element.muted &&
              element.volume > 0,
          );
          current.playback = { track: track.mediaStreamTrack, signal };
          playbackSignal.current = signal;
          setPlaybackVisualError(false);
        } catch {
          setPlaybackVisualError(true);
        }
        updateAgent(participant);
      }
    });
    room.on(RoomEvent.TrackUnsubscribed, (track) => {
      if (current.playback?.track === track.mediaStreamTrack) {
        current.playback.signal.close();
        current.playback = undefined;
        playbackSignal.current = null;
      }
      track.detach().forEach((element) => element.remove());
    });
    room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
      if (!current.stopped) {
        setSoundBlocked(!room.canPlaybackAudio);
        if (room.canPlaybackAudio)
          void current.playback?.signal.resume?.().catch(() => {});
      }
    });
    room.on(RoomEvent.Reconnecting, () => {
      if (!current.stopped) {
        current.inputReady = false;
        current.inputNotice = undefined;
        current.interviewNotice = undefined;
        clearHolds();
        void applyMicrophone(current);
        setPhase("reconnecting");
      }
    });
    room.on(RoomEvent.Reconnected, () => {
      if (!current.stopped) {
        current.inputReady = !!current.published;
        void applyMicrophone(current);
        syncInterview(current);
        setPhase("connected");
      }
    });
    room.on(RoomEvent.Disconnected, () => {
      disconnected();
    });
    room.on(RoomEvent.MediaDevicesError, (mediaError) =>
      fail(voiceError(mediaError)),
    );
    const versions = new Map<string, number>();
    room.registerTextStreamHandler(
      "lk.transcription",
      async (reader, participant) => {
        if (current.stopped) return;
        const owner = participant.identity === room.localParticipant.identity;
        if (
          !owner &&
          !room.remoteParticipants.get(participant.identity)?.isAgent
        )
          return;
        const attributes = reader.info.attributes || {};
        const segment = attributes["lk.segment_id"] || reader.info.id;
        const id = `${participant.identity}:${segment}`;
        const version = (versions.get(id) || 0) + 1;
        versions.set(id, version);
        let text = "";
        const update = (final: boolean, interrupted = false) => {
          const normalized = text.replace(/\s+/g, " ").trim();
          if (!normalized || current.stopped || versions.get(id) !== version)
            return;
          setCaptions((previous) => {
            // Check stream order when packets arrive, before React batches state
            // updates, so a newer partial cannot discard an accepted final.
            if (current.stopped) return previous;
            const index = previous.findIndex((item) => item.id === id);
            const existing = previous[index];
            // Late partial packets must never replace an already finalized phrase.
            if (existing?.final && !final) return previous;
            if (
              existing?.text === normalized &&
              existing.final === final &&
              !!existing.interrupted === interrupted
            )
              return previous;
            const caption: Caption = {
              id,
              speaker: owner ? "You" : "Orbit",
              text: normalized,
              final,
              interrupted,
            };
            const next = [...previous];
            if (index >= 0) next[index] = caption;
            else next.push(caption);
            return next.slice(-60);
          });
        };
        try {
          // Agent streams send deltas; user streams send a fresh full snapshot per update.
          // Accumulate within one stream, then replace the matching stable segment.
          for await (const chunk of reader.withAbortSignal(
            current.abort.signal,
          )) {
            if (current.stopped) return;
            text += chunk;
            update(false);
          }
          update(reader.info.attributes?.["lk.transcription_final"] === "true");
        } catch {
          if (!current.stopped) update(false, true);
        }
      },
    );
    // Unlock browser playback within the Start conversation user gesture.
    void room.startAudio().catch(() => {
      if (!current.stopped) setSoundBlocked(true);
    });
    try {
      // An earlier Room may still be releasing a publish/microphone lock.
      // Reserve this attempt synchronously, but don't start another connection
      // until teardown has completed.
      if (closing.current) await closing.current;
      if (current.stopped) return;
      const mic = await createLocalAudioTrack({
        echoCancellation: true,
        noiseSuppression: false,
        autoGainControl: true,
        channelCount: 1,
      });
      if (current.stopped) {
        mic.stop();
        return;
      }
      current.mic = mic;
      current.gate = new MicrophoneGate(mic, (enabled) => {
        if (current.stopped) return;
        setMuted(!enabled);
        notifyInput(current, enabled);
        if (enabled) {
          if (!current.signal) analyseMicrophone(current);
        } else {
          current.signal?.close();
          current.signal = undefined;
          if (attempt.current === current) microphoneSignal.current = null;
        }
      });
      if (inputModeRef.current === "push-to-talk")
        await current.gate.setEnabled(false);
      if (current.stopped) return;
      const credentials = await api<Credentials>("/voice/sessions", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: conversationId,
          ...(interviewRef.current ? { interview: true } : {}),
        }),
        signal: current.abort.signal,
      });
      current.sessionId = credentials.session_id;
      if (current.stopped) {
        deleteSession(current);
        return;
      }
      if (credentials.conversation_id)
        setConversationId(credentials.conversation_id);
      await room.connect(credentials.url, credentials.token);
      if (current.stopped) {
        // Some transports finish connecting after an abort. Close that late
        // connection without publishing or updating the newer attempt.
        if (room.state === ConnectionState.Connected)
          await room.disconnect().catch(() => {});
        return;
      }
      if (room.state !== ConnectionState.Connected)
        throw new Error(
          "The voice connection closed before the microphone was ready. Start a new conversation to reconnect.",
        );
      current.publishing = room.localParticipant.publishTrack(mic);
      try {
        await current.publishing;
      } finally {
        current.publishing = undefined;
      }
      if (current.stopped) return;
      if (room.state !== ConnectionState.Connected)
        throw new Error(
          "The voice connection was interrupted. Start a new conversation to reconnect.",
        );
      current.published = true;
      current.inputReady = true;
      room.remoteParticipants.forEach(updateAgent);
      await applyMicrophone(current);
      if (current.stopped) return;
      setPhase("connected");
      setSoundBlocked(!room.canPlaybackAudio);
      if (!current.agentReady)
        current.timer = setTimeout(
          () =>
            fail(
              "Orbit has not joined yet. Make sure the Orbit voice worker is running, then try again.",
            ),
          30000,
        );
    } catch (cause) {
      if (!current.stopped) fail(voiceError(cause));
    }
  }
  async function toggleMic() {
    const current = attempt.current;
    if (!current?.mic || current.stopped || muting) return;
    setMuting(true);
    try {
      handsFreeMuted.current = !handsFreeMuted.current;
      await applyMicrophone(current);
    } catch (cause) {
      setError(new Error(voiceError(cause)));
    } finally {
      setMuting(false);
    }
  }
  async function enableSound() {
    try {
      await Promise.all([
        attempt.current?.room.startAudio(),
        attempt.current?.playback?.signal.resume?.(),
      ]);
      setSoundBlocked(!attempt.current?.room.canPlaybackAudio);
    } catch (cause) {
      setError(new Error(voiceError(cause)));
    }
  }
  const live = phase === "connected";
  const underway = ["connecting", "connected", "reconnecting"].includes(phase);
  const userCaption = [...captions]
    .reverse()
    .find((item) => item.speaker === "You");
  const interviewerCaption = [...captions]
    .reverse()
    .find((item) => item.speaker === "Orbit");
  const status =
    phase === "idle"
      ? "A conversation away."
      : phase === "ended"
        ? "Conversation ended"
        : phase === "reconnecting"
          ? "Reconnecting…"
          : !live || !attempt.current?.agentReady
            ? "Connecting to Orbit…"
            : agentState === "speaking"
              ? "Orbit is speaking"
              : agentState === "thinking"
                ? "Orbit is thinking"
                : muted
                  ? "Microphone paused"
                  : "Orbit is listening";
  const content = (
    <div className="browser-voice">
      <VoiceSphere
        reactive
        signal={microphoneSignal}
        playbackSignal={playbackSignal}
        state={
          live && attempt.current?.agentReady
            ? agentState
            : phase === "ended"
              ? "completed"
              : phase
        }
      />
      <div className="browser-voice-status" role="status">
        <span className={`live-dot ${!live ? "inactive" : ""}`} />
        {status}
      </div>
      <p className="browser-voice-description">
        {phase === "idle"
          ? "Use your microphone and speakers to talk about your plans, tasks or anything on your mind."
          : phase === "ended"
            ? "Start another conversation whenever you’re ready."
            : inputMode === "push-to-talk"
              ? "Hold Space or the talk button while speaking. Release to pause your microphone."
              : "Speak naturally. You can interrupt Orbit or pause your microphone anytime."}
      </p>
      <ErrorBox error={error} />
      {error && <a href="/#/connections">Fix connections</a>}
      {(visualError || playbackVisualError) && (
        <p className="browser-visual-note">
          Voice visualization is unavailable in this browser.
        </p>
      )}
      {soundBlocked && underway && (
        <Button variant="secondary" onClick={enableSound}>
          <Volume2 size={16} />
          Enable sound
        </Button>
      )}
      <div className="browser-voice-controls">
        {underway ? (
          <>
            {inputMode === "hands-free" && (
              <Button
                variant="secondary"
                onClick={toggleMic}
                disabled={!live || muting}
              >
                {muted ? <MicOff size={17} /> : <Mic size={17} />}
                {muted ? "Unmute microphone" : "Mute microphone"}
              </Button>
            )}
            <Button variant="danger" onClick={end}>
              <PhoneOff size={17} />
              End conversation
            </Button>
          </>
        ) : (
          <Button onClick={start} disabled={restoring || startingNew}>
            <Mic size={17} />
            {phase === "ended" ? "Talk again" : "Start conversation"}
          </Button>
        )}
      </div>
      <p className="browser-voice-note">
        Microphone access starts when you choose Start or hold to talk. Sessions
        last up to 10 minutes.
      </p>
      {(underway || captions.length > 0) && (
        <section className="browser-captions" aria-label="Live transcription">
          <header>
            <h3>Conversation</h3>
            <span>{underway ? "LIVE TRANSCRIPTION" : "TRANSCRIPT"}</span>
          </header>
          <div
            ref={log}
            role="log"
            aria-live="off"
            aria-label="Conversation captions"
            onScroll={() => {
              const element = log.current;
              if (element)
                followCaptions.current =
                  element.scrollHeight -
                    element.scrollTop -
                    element.clientHeight <
                  40;
            }}
          >
            {!captions.length && (
              <div className="captions-empty">
                <Mic size={16} />
                <span>Your words appear here as you speak.</span>
              </div>
            )}
            {captions.map((caption) => (
              <p
                key={caption.id}
                className={`caption-line ${caption.speaker === "You" ? "from-user" : "from-orbit"} ${caption.final ? "final" : caption.interrupted ? "interrupted" : "interim"}`}
              >
                <strong>{caption.speaker}</strong>
                <span className="caption-copy">{caption.text}</span>
              </p>
            ))}
          </div>
          <span className="sr-only" role="status">
            {(() => {
              const last = [...captions].reverse().find((item) => item.final);
              return last ? `${last.speaker}: ${last.text}` : "";
            })()}
          </span>
        </section>
      )}
      <div ref={audio} className="browser-audio" aria-hidden="true" />
    </div>
  );
  if (presentation === "page")
    return (
      <main className="voice-entry">
        <header className="voice-entry-header">
          <a href="#/home" className="brand" aria-label="Orbit home">
            <span>
              orbit<span className="brand-period">.</span>
            </span>
          </a>
          <div className="voice-entry-actions">
            <Button
              variant="secondary"
              className={`voice-mode-button ${inputMode === "hands-free" ? "is-active" : ""}`}
              aria-label={
                inputMode === "hands-free"
                  ? "Disable hands-free listening"
                  : "Enable hands-free listening"
              }
              aria-pressed={inputMode === "hands-free"}
              title={
                inputMode === "hands-free"
                  ? "Return to hold-to-talk and pause the microphone"
                  : "Listen continuously without holding Space"
              }
              disabled={restoring || startingNew || !!selectingSession}
              onClick={toggleHandsFree}
            >
              <Headphones size={14} /> Hands-free
            </Button>
            <Button
              variant="secondary"
              className={`voice-mode-button ${interview ? "is-active" : ""}`}
              aria-label={
                interview ? "Stop interview mode" : "Start interview mode"
              }
              aria-pressed={interview}
              title="Friendly mock interview about you, your projects, technical concepts and reasoning. Starts hands-free listening."
              disabled={restoring || startingNew || !!selectingSession}
              onClick={toggleInterview}
            >
              <BriefcaseBusiness size={14} /> Interview
            </Button>
            <Button
              variant="secondary"
              className="voice-sessions-button"
              onClick={() => {
                clearHolds();
                setSessionsOpen(true);
              }}
              disabled={restoring || startingNew || !!selectingSession}
              aria-haspopup="dialog"
              aria-expanded={sessionsOpen}
            >
              <History size={13} /> Sessions
            </Button>
            <Button
              variant="secondary"
              className="voice-new-session"
              onClick={newSession}
              busy={startingNew}
              disabled={restoring || !!selectingSession}
            >
              <Plus size={13} /> New session
            </Button>
            <a
              className="voice-workspace-link"
              href="#/overview"
              onClick={() => {
                release(attempt.current);
                navigate("overview");
              }}
            >
              Workspace <span aria-hidden="true">↗</span>
            </a>
          </div>
        </header>
        {sessionsOpen && (
          <VoiceSessions
            currentId={conversationId}
            selectingId={selectingSession}
            onSelect={selectSession}
            onClose={() => setSessionsOpen(false)}
          />
        )}
        <VoiceActivities items={activities} />
        <section className="voice-center" aria-label="Talk to Orbit">
          <h1 className="sr-only">Talk to Orbit</h1>
          <button
            type="button"
            className={`voice-animation-button ${underway ? "is-active" : ""}`}
            onClick={(event) => {
              if (touchHoldClick.current && event.detail > 0) {
                touchHoldClick.current = false;
                return;
              }
              if (underway) end();
              else void start();
            }}
            onPointerDown={(event) => {
              touchHoldClick.current =
                event.pointerType === "touch" || event.pointerType === "pen";
              if (!touchHoldClick.current || event.button !== 0) return;
              event.preventDefault();
              try {
                event.currentTarget.setPointerCapture(event.pointerId);
              } catch {
                /* Release and window blur also close the mic. */
              }
              beginHold("pointer");
            }}
            onPointerUp={() => endHold("pointer")}
            onPointerCancel={() => endHold("pointer")}
            onLostPointerCapture={() => endHold("pointer")}
            onContextMenu={(event) => {
              event.preventDefault();
              clearHolds();
            }}
            disabled={restoring || startingNew || !!selectingSession}
            aria-pressed={underway}
            aria-describedby="home-voice-status home-talk-hint"
            aria-keyshortcuts="Space"
            title={
              underway ? "Click to end conversation" : "Click to talk to Orbit"
            }
            aria-label={
              underway
                ? "End conversation with Orbit"
                : "Start conversation with Orbit"
            }
          >
            <VoiceSphere
              floating
              reactive
              signal={microphoneSignal}
              playbackSignal={playbackSignal}
              state={
                live && attempt.current?.agentReady
                  ? agentState
                  : phase === "ended"
                    ? "completed"
                    : phase
              }
            />
            <span className="voice-tap-label" aria-hidden="true">
              Tap to ask
            </span>
          </button>
          <span id="home-voice-status" className="sr-only" role="status">
            {status}.{" "}
            {underway
              ? "Activate the sphere to end the conversation."
              : "Activate the sphere to start speaking with Orbit."}
          </span>
          <div className="voice-entry-feedback">
            <HomeTranscript
              caption={
                underway
                  ? interview
                    ? interviewerCaption || userCaption
                    : userCaption
                  : undefined
              }
            />
            {error && <a href="/#/connections">Fix connections</a>}
            <ErrorBox
              error={
                error ||
                (visualError || playbackVisualError
                  ? new Error(
                      "Voice visualization is unavailable in this browser.",
                    )
                  : null)
              }
            />
            {soundBlocked && underway && (
              <Button
                variant="secondary"
                onClick={enableSound}
                className="sound-enable-btn"
              >
                <Volume2 size={16} />
                Enable sound
              </Button>
            )}
          </div>
        </section>
        <p
          id="home-talk-hint"
          className={`voice-home-hint ${holding && live && !muted ? "is-talking" : ""}`}
          aria-live="polite"
        >
          {underway && (!live || !attempt.current?.agentReady) ? (
            phase === "reconnecting" ? (
              "Reconnecting…"
            ) : (
              "Connecting to Orbit…"
            )
          ) : inputMode === "hands-free" ? (
            <>
              {interview
                ? `Interview${interviewStatus?.question_count ? ` · ${interviewStatus.category} · ${interviewStatus.difficulty}` : ""}. `
                : ""}
              {live && !muted
                ? "Hands-free listening — speak naturally"
                : underway
                  ? "Microphone paused"
                  : "Hands-free ready — click the globe to begin"}
            </>
          ) : holding && live && !muted ? (
            "Listening — release to pause"
          ) : (
            <>
              <span className="voice-hint-keyboard">Hold Space to talk</span>
              <span className="voice-hint-touch">Hold the globe to talk</span>
            </>
          )}
        </p>
        <div ref={audio} className="browser-audio" aria-hidden="true" />
      </main>
    );
  return (
    <Modal
      title="Talk to Orbit"
      subtitle="A voice conversation, right here in your browser."
      onClose={() => {
        release(attempt.current);
        close();
      }}
    >
      {content}
    </Modal>
  );
}
