import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import BrowserVoice from "./BrowserVoice";

function pending<T = void>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

const sdk = vi.hoisted(() => ({
  createMic: vi.fn(),
  createSignal: vi.fn(),
  createPlaybackSignal: vi.fn(),
  rooms: [] as any[],
  publishedStates: [] as boolean[],
  publish: vi.fn(),
}));
vi.mock("./microphone-signal", () => ({
  createMicrophoneSignal: sdk.createSignal,
  createPlaybackSignal: sdk.createPlaybackSignal,
}));
vi.mock("livekit-client", () => {
  const events = Object.fromEntries(
    [
      "ParticipantConnected",
      "ParticipantAttributesChanged",
      "ParticipantDisconnected",
      "TrackSubscribed",
      "TrackUnsubscribed",
      "AudioPlaybackStatusChanged",
      "Reconnecting",
      "Reconnected",
      "Disconnected",
      "MediaDevicesError",
      "TranscriptionReceived",
      "DataReceived",
    ].map((name) => [name, name]),
  );
  class Room {
    state = "disconnected";
    textHandlers = new Map<string, Function>();
    registerTextStreamHandler(topic: string, callback: Function) {
      this.textHandlers.set(topic, callback);
    }
    unregisterTextStreamHandler(topic: string) {
      this.textHandlers.delete(topic);
    }
    handlers = new Map<string, Function>();
    remoteParticipants = new Map([
      [
        "agent",
        {
          identity: "agent",
          isAgent: true,
          attributes: { "lk.agent.state": "listening" },
        },
      ],
    ]);
    localParticipant = {
      identity: "owner",
      publishData: vi.fn(async () => {}),
      publishTrack: vi.fn(async (track: any) => {
        sdk.publishedStates.push(track.mediaStreamTrack.enabled);
        return await sdk.publish(track);
      }),
    };
    canPlaybackAudio = true;
    connect = vi.fn(async () => {
      this.state = "connected";
    });
    disconnect = vi.fn(async () => {
      this.state = "disconnected";
    });
    startAudio = vi.fn(async () => {});
    on(event: string, callback: Function) {
      this.handlers.set(event, callback);
      return this;
    }
    emit(event: string, ...args: any[]) {
      if (event === "Reconnecting") this.state = "reconnecting";
      if (event === "Reconnected") this.state = "connected";
      if (event === "Disconnected") this.state = "disconnected";
      this.handlers.get(event)?.(...args);
    }
    removeAllListeners() {
      this.handlers.clear();
    }
    constructor() {
      sdk.rooms.push(this);
    }
  }
  return {
    Room,
    ConnectionState: {
      Connected: "connected",
      Connecting: "connecting",
      Reconnecting: "reconnecting",
      Disconnected: "disconnected",
    },
    RoomEvent: events,
    Track: { Kind: { Audio: "audio" } },
    createLocalAudioTrack: sdk.createMic,
  };
});
let mic: {
  mediaStreamTrack: MediaStreamTrack;
  stop: ReturnType<typeof vi.fn>;
  mute: ReturnType<typeof vi.fn>;
  unmute: ReturnType<typeof vi.fn>;
};
let fetcher: ReturnType<typeof vi.fn>;
beforeEach(() => {
  sdk.rooms.length = 0;
  sdk.publishedStates.length = 0;
  sdk.createMic.mockReset();
  sdk.publish.mockReset().mockResolvedValue(undefined);
  sdk.createPlaybackSignal.mockReset().mockImplementation(() => ({
    read: vi.fn(() => ({ level: 0, low: 0, mid: 0, high: 0 })),
    close: vi.fn(),
    resume: vi.fn(async () => {}),
  }));
  sdk.createSignal.mockReset().mockImplementation(() => ({
    read: vi.fn(() => ({ level: 0, low: 0, mid: 0, high: 0 })),
    close: vi.fn(),
  }));
  mic = {
    mediaStreamTrack: { enabled: true, readyState: "live" } as MediaStreamTrack,
    stop: vi.fn(),
    mute: vi.fn(async () => {}),
    unmute: vi.fn(async () => {}),
  };
  sdk.createMic.mockResolvedValue(mic);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.setAttribute("open", "");
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.removeAttribute("open");
    },
  });
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn() },
  });
  vi.stubGlobal("isSecureContext", true);
  fetcher = vi.fn(
    async (_path: string, options: RequestInit) =>
      new Response(
        options.method === "DELETE"
          ? null
          : _path.endsWith("/voice/conversations/current")
            ? JSON.stringify({
                conversation: null,
                messages: [],
                activities: [],
              })
            : _path.endsWith("/voice/conversations")
              ? JSON.stringify({
                  conversation: {
                    id: "f".repeat(32),
                    title: "New conversation",
                  },
                  messages: [],
                  activities: [],
                })
              : _path.includes("/voice/conversations?")
                ? JSON.stringify({
                    conversations: [],
                    total: 0,
                    next_offset: null,
                  })
                : JSON.stringify({
                    session_id: "test-session",
                    url: "wss://offline.example",
                    token: "room-scoped-token",
                    max_duration_seconds: 600,
                  }),
        { status: options.method === "DELETE" ? 204 : 201 },
      ),
  );
  vi.stubGlobal("fetch", fetcher);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("hands-free and interview controls", () => {
  it("opens the mic continuously by explicit button, switches back to Space, and releases on end", async () => {
    render(<BrowserVoice presentation="page" close={() => {}} />);
    const user = userEvent.setup();
    const enable = await screen.findByRole("button", {
      name: "Enable hands-free listening",
    });
    await waitFor(() => expect(enable).toBeEnabled());
    expect(sdk.createMic).not.toHaveBeenCalled();
    await user.click(enable);
    await waitFor(() =>
      expect(
        screen.getByText("Hands-free listening — speak naturally"),
      ).toBeVisible(),
    );
    expect(mic.mediaStreamTrack.enabled).toBe(true);
    expect(sdk.rooms).toHaveLength(1);
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    fireEvent.keyUp(document.body, { code: "Space", key: " " });
    expect(mic.mediaStreamTrack.enabled).toBe(true);
    await user.click(
      screen.getByRole("button", { name: "Disable hands-free listening" }),
    );
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(false));
    expect(screen.getByText("Hold Space to talk")).toBeVisible();
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    fireEvent.keyUp(document.body, { code: "Space", key: " " });
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await user.click(
      screen.getByRole("button", { name: "End conversation with Orbit" }),
    );
    await waitFor(() => expect(mic.stop).toHaveBeenCalledTimes(1));
  });

  it("starts an interview hands-free and can stop interviewing without disconnecting", async () => {
    render(<BrowserVoice presentation="page" close={() => {}} />);
    const user = userEvent.setup();
    const button = await screen.findByRole("button", {
      name: "Start interview mode",
    });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    await waitFor(() => expect(sdk.rooms[0]?.state).toBe("connected"));
    const request = fetcher.mock.calls.find(
      ([path, options]) =>
        path.endsWith("/voice/sessions") && options.method === "POST",
    );
    expect(JSON.parse(request![1].body)).toMatchObject({ interview: true });
    expect(
      screen.getByRole("button", { name: "Disable hands-free listening" }),
    ).toHaveAttribute("aria-pressed", "true");
    await user.click(
      screen.getByRole("button", { name: "Stop interview mode" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishData).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({ topic: "orbit.controls", reliable: true }),
      ),
    );
    const commands = sdk.rooms[0].localParticipant.publishData.mock.calls.map(
      ([data]: [Uint8Array]) => JSON.parse(new TextDecoder().decode(data)),
    );
    expect(commands).toContainEqual({ type: "interview", enabled: false });
    expect(sdk.rooms[0].disconnect).not.toHaveBeenCalled();
    expect(mic.mediaStreamTrack.enabled).toBe(true);
  });

  it("changes a running push-to-talk conversation to hands-free without creating another room", async () => {
    render(<BrowserVoice presentation="page" close={() => {}} />);
    const user = userEvent.setup();
    const sphere = await screen.findByRole("button", {
      name: "Start conversation with Orbit",
    });
    await waitFor(() => expect(sphere).toBeEnabled());
    await user.click(sphere);
    await waitFor(() => expect(sdk.rooms[0]?.state).toBe("connected"));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await user.click(
      screen.getByRole("button", { name: "Enable hands-free listening" }),
    );
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    expect(sdk.rooms).toHaveLength(1);
  });
});

function makeReader(
  segment: string,
  chunks: AsyncGenerator<string>,
  final: boolean,
) {
  return {
    info: {
      id: `stream-${segment}`,
      attributes: {
        "lk.segment_id": segment,
        "lk.transcription_final": String(final),
        "lk.transcribed_track_id": "microphone",
      },
    },
    withAbortSignal() {
      return this;
    },
    [Symbol.asyncIterator]() {
      return chunks;
    },
  };
}
async function sendTranscript(
  room: any,
  text: string | string[],
  { speaker = "owner", segment = "line1", final = true } = {},
) {
  async function* chunks() {
    for (const chunk of typeof text === "string" ? [text] : text) yield chunk;
  }
  await room.textHandlers.get("lk.transcription")(
    makeReader(segment, chunks(), final),
    { identity: speaker },
  );
}

describe("browser voice", () => {
  async function pushToTalk({ connect = true } = {}) {
    const user = userEvent.setup();
    const view = render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Start conversation with Orbit" }),
      ).toBeEnabled(),
    );
    // A shortcut from the page must not act like Space on a focused button.
    (document.activeElement as HTMLElement)?.blur();
    if (connect) {
      await user.click(
        screen.getByRole("button", { name: "Start conversation with Orbit" }),
      );
      await waitFor(() =>
        expect(sdk.rooms[0]?.localParticipant.publishTrack).toHaveBeenCalled(),
      );
      await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(false));
      (document.activeElement as HTMLElement)?.blur();
    }
    return { user, ...view };
  }

  it("publishes muted in push-to-talk, listens only while Space is held, and keeps the room open", async () => {
    await pushToTalk();
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(sdk.publishedStates).toEqual([false]);
    expect(mic.mute).toHaveBeenCalledOnce();
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    fireEvent.keyDown(document.body, { code: "Space", key: " ", repeat: true });
    await waitFor(() =>
      expect(
        screen.getByText("Listening — release to pause"),
      ).toBeInTheDocument(),
    );
    expect(mic.unmute).toHaveBeenCalledOnce();
    expect(mic.mediaStreamTrack.enabled).toBe(true);
    fireEvent.keyUp(window, { code: "Space", key: " " });
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await waitFor(() => expect(mic.mute).toHaveBeenCalledTimes(2));
    expect(sdk.rooms[0].disconnect).not.toHaveBeenCalled();
    expect(mic.stop).not.toHaveBeenCalled();
  });

  it("holding Space can connect, and release before permission resolves never opens input", async () => {
    let allow!: (value: typeof mic) => void;
    sdk.createMic.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          allow = resolve;
        }),
    );
    await pushToTalk({ connect: false });
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    expect(sdk.createMic).toHaveBeenCalledOnce();
    fireEvent.keyUp(window, { code: "Space", key: " " });
    await act(async () => {
      allow(mic);
    });
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(mic.unmute).not.toHaveBeenCalled();
  });

  it("waits for the actual agent before enabling held input or showing Listening", async () => {
    sdk.createMic.mockImplementationOnce(async () => {
      sdk.rooms[0].remoteParticipants.clear();
      return mic;
    });
    await pushToTalk({ connect: false });
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(mic.unmute).not.toHaveBeenCalled();
    expect(document.getElementById("home-talk-hint")).toHaveTextContent(
      "Connecting to Orbit",
    );
    act(() =>
      sdk.rooms[0].emit("ParticipantConnected", {
        identity: "agent",
        isAgent: true,
        attributes: { "lk.agent.state": "listening" },
      }),
    );
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    expect(document.getElementById("home-talk-hint")).toHaveTextContent(
      "Listening — release to pause",
    );
    fireEvent.keyUp(window, { code: "Space", key: " " });
    expect(mic.mediaStreamTrack.enabled).toBe(false);
  });

  it("releases on window blur, hidden tabs, and reconnect without reopening automatically", async () => {
    await pushToTalk();
    const press = async () => {
      fireEvent.keyDown(document.body, { code: "Space", key: " " });
      await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    };
    await press();
    fireEvent.blur(window);
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await press();
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    fireEvent(document, new Event("visibilitychange"));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: false,
    });
    await press();
    const unmuteCount = mic.unmute.mock.calls.length;
    act(() => sdk.rooms[0].emit("Reconnecting"));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    act(() => sdk.rooms[0].emit("Reconnected"));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "End conversation with Orbit" }),
      ).toBeEnabled(),
    );
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await waitFor(() =>
      expect(mic.mute.mock.calls.length).toBeGreaterThanOrEqual(2),
    );
    expect(mic.unmute).toHaveBeenCalledTimes(unmuteCount);
  });

  it("does not intercept typing, buttons, modified shortcuts or composition", async () => {
    const { container } = await pushToTalk();
    for (const tag of ["input", "textarea", "select", "button", "a", "div"]) {
      const field = document.createElement(tag);
      if (tag === "div") field.setAttribute("contenteditable", "true");
      container.appendChild(field);
      fireEvent.keyDown(field, { code: "Space", key: " " });
    }
    for (const modifier of [
      { ctrlKey: true },
      { metaKey: true },
      { altKey: true },
      { isComposing: true },
    ]) {
      fireEvent.keyDown(document.body, {
        code: "Space",
        key: " ",
        ...modifier,
      });
    }
    expect(mic.unmute).not.toHaveBeenCalled();
    expect(mic.mediaStreamTrack.enabled).toBe(false);
  });

  it("supports touch/pointer hold and cancels even when released outside the button", async () => {
    await pushToTalk();
    const hold = screen.getByRole("button", {
      name: "End conversation with Orbit",
    });
    const down = () => {
      const event = new MouseEvent("pointerdown", { button: 0, bubbles: true });
      Object.defineProperty(event, "pointerType", { value: "touch" });
      fireEvent(hold, event);
    };
    down();
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    fireEvent(
      window,
      new MouseEvent("pointerup", { button: 0, bubbles: true }),
    );
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await waitFor(() => expect(mic.mute).toHaveBeenCalledTimes(2));
    fireEvent.click(hold, { detail: 1 });
    expect(sdk.rooms[0].disconnect).not.toHaveBeenCalled();
    down();
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    fireEvent(window, new Event("pointercancel"));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
  });

  it("shows a plain bottom hint with no input-mode or talk buttons", async () => {
    await pushToTalk({ connect: false });
    expect(screen.getByText("Hold Space to talk").closest("button")).toBeNull();
    expect(document.getElementById("home-talk-hint")?.tagName).toBe("P");
    for (const name of ["Hands-free", "Push to talk", "Hold to talk"])
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });

  it("Space on the focused globe talks instead of ending the call", async () => {
    const { user } = await pushToTalk();
    screen.getByRole("button", { name: "End conversation with Orbit" }).focus();
    await user.keyboard("[Space>]");
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    await user.keyboard("[/Space]");
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(sdk.rooms[0].disconnect).not.toHaveBeenCalled();
  });

  it("can hold Space from the minimal home without selecting an input mode", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Start conversation with Orbit" }),
      ).toBeEnabled(),
    );
    await user.keyboard("[Space>]");
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    expect(sdk.createMic).toHaveBeenCalledOnce();
    await user.keyboard("[/Space]");
    expect(mic.mediaStreamTrack.enabled).toBe(false);
  });

  it("mutes before opening saved sessions and cannot activate input behind that dialog", async () => {
    const { user } = await pushToTalk();
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    await waitFor(() => expect(mic.mediaStreamTrack.enabled).toBe(true));
    await user.click(screen.getByRole("button", { name: "Sessions" }));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    fireEvent.keyDown(document.body, { code: "Space", key: " " });
    expect(mic.mediaStreamTrack.enabled).toBe(false);
  });

  it("browses paginated sessions without stopping audio, then resumes and remembers an older conversation", async () => {
    const fallback = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    const current = {
      id: "e".repeat(32),
      title: "Current conversation",
      created_at: 1793740000,
      updated_at: 1793740000,
      message_count: 2,
    };
    const older = { ...current, id: "d".repeat(32), title: "Solar research" };
    const saved = (id: string) => ({
      conversation: id === current.id ? current : older,
      messages: [],
      activities: [
        {
          id: "c".repeat(32),
          kind: "task",
          action: "create",
          title:
            id === current.id ? "Current task" : "Earlier research reminder",
          status: "succeeded",
        },
      ],
    });
    let active = current.id;
    fetcher.mockImplementation(async (path, options) => {
      if (path.endsWith("/voice/conversations/current"))
        return new Response(JSON.stringify(saved(active)));
      if (path.endsWith("/voice/conversations?limit=20&offset=0"))
        return new Response(
          JSON.stringify({
            conversations: [current],
            total: 2,
            next_offset: 20,
          }),
        );
      if (path.endsWith("/voice/conversations?limit=20&offset=20"))
        return new Response(
          JSON.stringify({
            conversations: [older],
            total: 2,
            next_offset: null,
          }),
        );
      if (path.endsWith(`/voice/conversations/${older.id}/activate`)) {
        active = older.id;
        return new Response(JSON.stringify(saved(active)));
      }
      return fallback(path, options);
    });
    const user = userEvent.setup();
    const view = render(<BrowserVoice close={vi.fn()} presentation="page" />);
    expect(
      await screen.findByRole("complementary", { name: "Orbit activity" }),
    ).toHaveTextContent("Current task");
    const sessionsButton = screen.getByRole("button", { name: "Sessions" });
    expect(sessionsButton.parentElement).toBe(
      screen.getByRole("button", { name: "New session" }).parentElement,
    );
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    await user.click(sessionsButton);
    await screen.findByRole("dialog", { name: "Sessions" });
    expect(
      await screen.findByRole("button", {
        name: "Resume Current conversation",
      }),
    ).toBeDisabled();
    expect(mic.stop).not.toHaveBeenCalled();
    await user.click(
      screen.getByRole("button", { name: "Load older sessions" }),
    );
    await user.click(
      await screen.findByRole("button", { name: "Resume Solar research" }),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Sessions" }),
      ).not.toBeInTheDocument(),
    );
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(sdk.rooms[0].disconnect).toHaveBeenCalledOnce();
    expect(
      screen.getByRole("complementary", { name: "Orbit activity" }),
    ).toHaveTextContent("Earlier research reminder");
    expect(
      screen.getByRole("complementary", { name: "Orbit activity" }),
    ).not.toHaveTextContent("Current task");
    expect(sdk.createMic).toHaveBeenCalledOnce();
    const activation = fetcher.mock.calls.find(([path]) =>
      path.endsWith("/activate"),
    )!;
    expect(activation[1].method).toBe("POST");
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[1].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const starts = fetcher.mock.calls.filter(
      ([path]) => path === "/api/v1/voice/sessions",
    );
    expect(JSON.parse(starts[1][1].body)).toEqual({
      conversation_id: older.id,
    });
    view.unmount();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    expect(
      await screen.findByRole("complementary", { name: "Orbit activity" }),
    ).toHaveTextContent("Earlier research reminder");
    expect(sdk.createMic).toHaveBeenCalledTimes(2);
  });
  it("keeps the current call and history if resuming fails, and lets the selection be retried", async () => {
    const fallback = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    const older = {
      id: "d".repeat(32),
      title: "Earlier discussion",
      created_at: 1793740000,
      updated_at: 1793740000,
      message_count: 4,
    };
    let attempts = 0;
    fetcher.mockImplementation(async (path, options) => {
      if (path.includes("/voice/conversations?"))
        return new Response(
          JSON.stringify({
            conversations: [older],
            total: 1,
            next_offset: null,
          }),
        );
      if (path.endsWith("/activate")) {
        attempts++;
        return attempts === 1
          ? new Response(
              JSON.stringify({ detail: "Could not open saved session." }),
              { status: 503 },
            )
          : new Response(
              JSON.stringify({
                conversation: older,
                messages: [],
                activities: [],
              }),
            );
      }
      return fallback(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Sessions" })).toBeEnabled(),
    );
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    await user.click(screen.getByRole("button", { name: "Sessions" }));
    await user.click(
      await screen.findByRole("button", { name: "Resume Earlier discussion" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not open saved session.",
    );
    expect(mic.stop).not.toHaveBeenCalled();
    expect(sdk.rooms[0].disconnect).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Sessions" }),
      ).not.toBeInTheDocument(),
    );
    expect(attempts).toBe(2);
    expect(mic.stop).toHaveBeenCalledOnce();
  });
  it("handles an unavailable or empty session list without opening the microphone", async () => {
    const fallback = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    let loads = 0;
    fetcher.mockImplementation(async (path, options) => {
      if (path.includes("/voice/conversations?")) {
        loads++;
        return loads === 1
          ? new Response(JSON.stringify({ detail: "Storage unavailable." }), {
              status: 503,
            })
          : new Response(
              JSON.stringify({
                conversations: [],
                total: 0,
                next_offset: null,
                retention: { min_seconds: 90, min_user_messages: 5 },
              }),
            );
      }
      return fallback(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Sessions" })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: "Sessions" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Storage unavailable.",
    );
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByText(
        "Longer conversations will appear here. Short sessions aren’t saved.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Saved after 90 seconds of conversation or 5 user messages/,
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Close dialog" }));
    expect(
      screen.queryByRole("dialog", { name: "Sessions" }),
    ).not.toBeInTheDocument();
    expect(sdk.createMic).not.toHaveBeenCalled();
  });
  it("restores saved activity on reopening and reconnects to the same conversation without opening the mic automatically", async () => {
    const fallback = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    const saved = {
      conversation: { id: "e".repeat(32), title: "Solar research" },
      messages: [],
      activities: [
        {
          id: "d".repeat(32),
          kind: "task",
          action: "create",
          title: "Saved research task",
          status: "succeeded",
          started_at: 1793740000000,
          finished_at: 1793740001000,
        },
      ],
    };
    fetcher.mockImplementation(async (path, options) =>
      path.endsWith("/voice/conversations/current")
        ? new Response(JSON.stringify(saved))
        : fallback(path, options),
    );
    const user = userEvent.setup();
    const view = render(<BrowserVoice close={vi.fn()} presentation="page" />);
    const panel = await screen.findByRole("complementary", {
      name: "Orbit activity",
    });
    expect(panel).toHaveTextContent("Saved research task");
    expect(sdk.createMic).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Show session activity history" }),
    ).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    expect(
      JSON.parse(
        fetcher.mock.calls.find(
          ([path]) => path === "/api/v1/voice/sessions",
        )![1].body,
      ),
    ).toEqual({ conversation_id: saved.conversation.id });
    view.unmount();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    expect(
      await screen.findByRole("complementary", { name: "Orbit activity" }),
    ).toHaveTextContent("Saved research task");
    expect(sdk.createMic).toHaveBeenCalledTimes(1);
  });
  it("ends live audio and starts a blank saved conversation with New session beside Workspace", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    const newSession = screen.getByRole("button", { name: "New session" });
    expect(newSession.parentElement).toBe(
      screen.getByRole("link", { name: /Workspace/ }).parentElement,
    );
    await waitFor(() => expect(newSession).toBeEnabled());
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    await user.click(newSession);
    await waitFor(() => expect(newSession).toBeEnabled());
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(sdk.rooms[0].disconnect).toHaveBeenCalledOnce();
    expect(sdk.createMic).toHaveBeenCalledOnce();
    expect(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    ).toHaveAttribute("aria-pressed", "false");
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[1].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const starts = fetcher.mock.calls.filter(
      ([path]) => path === "/api/v1/voice/sessions",
    );
    expect(JSON.parse(starts[1][1].body)).toEqual({
      conversation_id: "f".repeat(32),
    });
  });
  it("keeps saved activity if creating a new conversation fails", async () => {
    const fallback = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    fetcher.mockImplementation(async (path, options) => {
      if (path.endsWith("/voice/conversations/current"))
        return new Response(
          JSON.stringify({
            conversation: { id: "e".repeat(32), title: "Research" },
            messages: [],
            activities: [
              {
                id: "d".repeat(32),
                kind: "task",
                action: "create",
                title: "Saved task",
                status: "succeeded",
              },
            ],
          }),
        );
      if (path.endsWith("/voice/conversations"))
        return new Response(
          JSON.stringify({ detail: "Conversation storage is unavailable." }),
          { status: 503 },
        );
      return fallback(path, options);
    });
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await screen.findByRole("complementary", { name: "Orbit activity" });
    await userEvent.click(screen.getByRole("button", { name: "New session" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Conversation storage is unavailable.",
    );
    expect(
      screen.getByRole("complementary", { name: "Orbit activity" }),
    ).toHaveTextContent("Saved task");
    expect(sdk.createMic).not.toHaveBeenCalled();
  });
  it("shows named-list preparation and native task moves without falsely claiming reused lists were created", async () => {
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await userEvent
      .setup()
      .click(
        screen.getByRole("button", { name: "Start conversation with Orbit" }),
      );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const room = sdk.rooms[0];
    const packet = (value: unknown) =>
      act(() =>
        room.emit(
          "DataReceived",
          new TextEncoder().encode(JSON.stringify(value)),
          room.remoteParticipants.get("agent"),
          undefined,
          "orbit.activity",
        ),
      );
    const list = {
      id: "a".repeat(32),
      kind: "task_list",
      action: "create",
      title: "Development",
      status: "running",
    };
    packet(list);
    const panel = screen.getByRole("complementary", { name: "Orbit activity" });
    expect(panel).toHaveTextContent("Preparing task list…");
    packet({ ...list, status: "succeeded", result: { created: true } });
    expect(panel).toHaveTextContent("Task list created");
    packet({
      id: "b".repeat(32),
      kind: "task",
      action: "move",
      title: "IDE review",
      status: "succeeded",
      result: { scope: "Task list: Development", already_in_list: false },
    });
    expect(panel).toHaveTextContent("Task moved");
    expect(panel).toHaveTextContent("IDE review");
    expect(panel).toHaveTextContent("Task list: Development");
    packet({
      ...list,
      id: "c".repeat(32),
      status: "succeeded",
      result: { created: false },
    });
    expect(panel).toHaveTextContent("Task list ready");
    packet({
      id: "d".repeat(32),
      kind: "task",
      action: "move",
      title: "IDE review",
      status: "succeeded",
      result: { scope: "Task list: Development", already_in_list: true },
    });
    expect(panel).toHaveTextContent("Task already in list");
  });
  it("shows the matching task and scopes an empty secondary list so it cannot imply no tasks exist", async () => {
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await userEvent
      .setup()
      .click(
        screen.getByRole("button", { name: "Start conversation with Orbit" }),
      );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const room = sdk.rooms[0];
    const packet = (value: unknown) =>
      act(() =>
        room.emit(
          "DataReceived",
          new TextEncoder().encode(JSON.stringify(value)),
          room.remoteParticipants.get("agent"),
          undefined,
          "orbit.activity",
        ),
      );
    packet({
      id: "a".repeat(32),
      kind: "task",
      action: "search",
      title: "IDE code review",
      status: "succeeded",
      result: {
        count: 1,
        query: "IDE code review",
        scope: "All task lists",
        items: [
          {
            title: "Explore side-by-side IDE code review feature",
            subtitle: "To do · Engineering",
          },
        ],
      },
    });
    const panel = screen.getByRole("complementary", { name: "Orbit activity" });
    expect(panel).toHaveTextContent("1 matching task");
    expect(panel).toHaveTextContent("Search: IDE code review");
    expect(panel).toHaveTextContent(
      "Explore side-by-side IDE code review feature",
    );
    packet({
      id: "b".repeat(32),
      kind: "task",
      action: "list",
      title: "Tasks in Archive",
      status: "succeeded",
      result: { count: 0, scope: "Archive", items: [] },
    });
    expect(panel).toHaveTextContent("No tasks in Archive");
    expect(panel).not.toHaveTextContent("No tasks found");
    expect(panel).toHaveTextContent("1 matching task");
    packet({
      id: "c".repeat(32),
      kind: "task",
      action: "search",
      title: "Another feature",
      status: "failed",
    });
    expect(panel).toHaveTextContent("Couldn’t complete task search");
    expect(panel).not.toHaveTextContent("No matching tasks");
  });
  it("shows the recent six activities without a History control and retains them after ending", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const room = sdk.rooms[0];
    const packet = (value: unknown) =>
      act(() =>
        room.emit(
          "DataReceived",
          new TextEncoder().encode(JSON.stringify(value)),
          room.remoteParticipants.get("agent"),
          undefined,
          "orbit.activity",
        ),
      );
    for (let index = 0; index < 8; index++)
      packet({
        id: index.toString(16).padStart(32, "0"),
        kind: "task",
        action: "create",
        title: `History task ${index}`,
        status: "succeeded",
      });
    const panel = screen.getByRole("complementary", { name: "Orbit activity" });
    expect(
      within(
        screen.getByRole("list", { name: "Recent session activity" }),
      ).getAllByRole("listitem"),
    ).toHaveLength(6);
    expect(panel).not.toHaveTextContent("History task 0");
    expect(
      screen.queryByRole("button", { name: "Show session activity history" }),
    ).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "End conversation with Orbit" }),
    );
    expect(panel).toHaveTextContent("History task 7");
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    expect(panel).toHaveTextContent("History task 7");
    await user.click(screen.getByRole("button", { name: "New session" }));
    await waitFor(() =>
      expect(
        screen.queryByRole("complementary", { name: "Orbit activity" }),
      ).not.toBeInTheDocument(),
    );
  });
  it("shows queried tasks, calendar times, unread messages and sent-mail recipients on home", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const room = sdk.rooms[0];
    const packet = (value: unknown) =>
      act(() =>
        room.emit(
          "DataReceived",
          new TextEncoder().encode(JSON.stringify(value)),
          room.remoteParticipants.get("agent"),
          undefined,
          "orbit.activity",
        ),
      );
    const tasks = {
      id: "1".repeat(32),
      kind: "task",
      action: "list",
      title: "Your tasks",
      status: "running",
    };
    packet(tasks);
    const panel = screen.getByRole("complementary", { name: "Orbit activity" });
    expect(panel).toHaveTextContent("Finding tasks…");
    packet({
      ...tasks,
      status: "succeeded",
      result: {
        count: 2,
        timezone: "Asia/Kolkata",
        has_more: false,
        items: [
          {
            title: "Finish proposal",
            subtitle: "To do",
            when: "2030-11-04",
            date_only: true,
          },
          { title: "Read brief", subtitle: "Completed", completed: true },
        ],
      },
    });
    const taskList = screen.getByRole("list", { name: "task results" });
    expect(taskList).toHaveTextContent("Finish proposal");
    expect(taskList).toHaveTextContent("4 Nov");
    expect(taskList.querySelector(".is-completed")).toHaveTextContent(
      "Read brief",
    );
    expect(panel).toHaveTextContent("2 tasks found");
    packet({
      id: "2".repeat(32),
      kind: "event",
      action: "list",
      title: "Your calendar",
      status: "succeeded",
      result: {
        count: 1,
        timezone: "Asia/Kolkata",
        items: [
          {
            title: "Design review",
            subtitle: "Studio",
            when: "2030-11-04T04:00:00Z",
            ends_at: "2030-11-04T05:00:00Z",
          },
        ],
      },
    });
    const calendar = screen.getByRole("list", { name: "Calendar results" });
    expect(calendar).toHaveTextContent("Design review");
    expect(calendar).toHaveTextContent("9:30 AM – 10:30 AM");
    packet({
      id: "3".repeat(32),
      kind: "email",
      action: "list",
      title: "Unread email",
      status: "succeeded",
      result: {
        count: 1,
        items: [
          {
            title: "Planning review",
            subtitle: "Alex <alex@example.com>",
            preview: "See you tomorrow",
            unread: true,
          },
        ],
      },
    });
    const inbox = screen.getByRole("list", { name: "email results" });
    expect(inbox).toHaveTextContent("Planning review");
    expect(inbox).toHaveTextContent("Alex <alex@example.com>");
    expect(inbox).toHaveTextContent("Unread");
    packet({
      id: "4".repeat(32),
      kind: "email",
      action: "send",
      title: "Reply to Alex",
      status: "succeeded",
      result: { recipient: "alex@example.com" },
    });
    expect(panel).toHaveTextContent("Email sent");
    expect(panel).toHaveTextContent("To: alex@example.com");
    packet({
      id: "5".repeat(32),
      kind: "event",
      action: "list",
      title: "Your calendar",
      status: "succeeded",
      result: { count: 0, items: [] },
    });
    expect(panel).toHaveTextContent("No events found");
    packet({
      id: "6".repeat(32),
      kind: "email",
      action: "read",
      title: "Email",
      status: "succeeded",
      result: {
        count: 1,
        items: [{ title: "Read message" }],
        body: "Hello <script>alert(1)</script>",
        body_truncated: true,
      },
    });
    expect(panel).toHaveTextContent("Hello <script>alert(1)</script>");
    expect(panel.querySelector("script")).toBeNull();
    expect(panel).toHaveTextContent("Message shortened.");
  });
  it("shows real task and event progress beside the home globe, ticking only successful actions", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    expect(
      screen.queryByRole("complementary", { name: "Orbit activity" }),
    ).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const room = sdk.rooms[0];
    const agent = room.remoteParticipants.get("agent");
    const event = {
      id: "a".repeat(32),
      kind: "task",
      action: "create",
      title: "Prepare the proposal",
      status: "running",
    };
    const packet = (
      value: unknown,
      participant = agent,
      topic = "orbit.activity",
    ) => {
      act(() =>
        room.emit(
          "DataReceived",
          new TextEncoder().encode(JSON.stringify(value)),
          participant,
          undefined,
          topic,
        ),
      );
    };
    packet(event, { identity: "stranger", isAgent: false });
    packet(event, agent, "another.topic");
    packet({ ...event, status: "invented" });
    expect(
      screen.queryByRole("complementary", { name: "Orbit activity" }),
    ).not.toBeInTheDocument();
    packet(event);
    const panel = screen.getByRole("complementary", { name: "Orbit activity" });
    const task = within(panel).getByRole("listitem");
    expect(task).toHaveTextContent("Creating task…");
    expect(task).toHaveTextContent("Prepare the proposal");
    expect(
      task.querySelectorAll(".voice-activity-word").length,
    ).toBeGreaterThan(0);
    expect(task).toHaveClass("is-running");
    packet({ ...event, status: "succeeded" });
    expect(within(panel).getByRole("listitem")).toBe(task);
    expect(task).toHaveClass("is-succeeded");
    expect(task).toHaveTextContent("Task added");
    packet(event); // A delayed start packet cannot replace a confirmed completion.
    expect(task).toHaveClass("is-succeeded");
    packet({
      id: "b".repeat(32),
      kind: "event",
      action: "update",
      title: "Design review",
      status: "running",
    });
    const calendar = within(panel).getAllByRole("listitem")[1];
    expect(calendar).toHaveTextContent("Updating calendar event…");
    packet({
      id: "c".repeat(32),
      kind: "email",
      action: "send",
      title: "Proposal",
      status: "failed",
    });
    const mail = within(panel).getAllByRole("listitem")[2];
    expect(mail).toHaveTextContent("Email not confirmed");
    expect(mail).not.toHaveClass("is-succeeded");
    await user.click(
      screen.getByRole("button", { name: "End conversation with Orbit" }),
    );
    expect(calendar).toHaveClass("is-uncertain");
    expect(calendar).toHaveTextContent("Calendar event not confirmed");
    expect(task).toHaveClass("is-succeeded");
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    expect(panel).toHaveTextContent("Task added");
    expect(panel).toHaveTextContent("Calendar event not confirmed");
  });
  it("analyses the agent's attached audio, gates blocked playback and releases output analysis", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalled(),
    );
    const room = sdk.rooms[0];
    const element = document.createElement("audio");
    let paused = false;
    Object.defineProperty(element, "paused", { get: () => paused });
    const track = {
      kind: "audio",
      mediaStreamTrack: { enabled: true, readyState: "live" },
      attach: vi.fn(() => element),
      detach: vi.fn(() => [element]),
    };
    act(() =>
      room.emit(
        "TrackSubscribed",
        track,
        {},
        room.remoteParticipants.get("agent"),
      ),
    );
    expect(sdk.createPlaybackSignal).toHaveBeenCalledWith(
      track.mediaStreamTrack,
      expect.any(Function),
    );
    const canHear = sdk.createPlaybackSignal.mock.calls[0][1];
    const signal = sdk.createPlaybackSignal.mock.results[0].value;
    expect(canHear()).toBe(true);
    paused = true;
    expect(canHear()).toBe(false);
    paused = false;
    element.muted = true;
    expect(canHear()).toBe(false);
    element.muted = false;
    element.volume = 0;
    expect(canHear()).toBe(false);
    element.volume = 1;
    room.canPlaybackAudio = false;
    act(() => room.emit("AudioPlaybackStatusChanged"));
    expect(canHear()).toBe(false);
    await user.click(screen.getByRole("button", { name: "Enable sound" }));
    expect(signal.resume).toHaveBeenCalledOnce();
    act(() => room.emit("TrackUnsubscribed", track));
    expect(signal.close).toHaveBeenCalledOnce();
    expect(element).not.toBeInTheDocument();
    act(() =>
      room.emit(
        "TrackSubscribed",
        track,
        {},
        room.remoteParticipants.get("agent"),
      ),
    );
    const replacement = sdk.createPlaybackSignal.mock.results[1].value;
    await user.click(
      screen.getByRole("button", { name: "End conversation with Orbit" }),
    );
    expect(replacement.close).toHaveBeenCalledOnce();
  });
  it("waits for Start, connects browser audio, displays real agent state and captions, and releases resources on End", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    expect(sdk.createMic).not.toHaveBeenCalled();
    expect(
      fetcher.mock.calls.some(([path]) => path === "/api/v1/voice/sessions"),
    ).toBe(false);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    expect(await screen.findByText("Orbit is listening")).toBeInTheDocument();
    expect(sdk.createMic).toHaveBeenCalledWith(
      expect.objectContaining({
        echoCancellation: true,
        noiseSuppression: false,
        autoGainControl: true,
        channelCount: 1,
      }),
    );
    const room = sdk.rooms[0];
    expect(room.connect).toHaveBeenCalledWith(
      "wss://offline.example",
      "room-scoped-token",
    );
    expect(room.localParticipant.publishTrack).toHaveBeenCalledWith(mic);
    expect(sdk.createSignal).toHaveBeenCalledWith(mic.mediaStreamTrack);
    const firstSignal = sdk.createSignal.mock.results[0].value;
    await user.click(screen.getByRole("button", { name: "Mute microphone" }));
    expect(mic.mute).toHaveBeenCalledOnce();
    expect(firstSignal.close).toHaveBeenCalledOnce();
    await user.click(screen.getByRole("button", { name: "Unmute microphone" }));
    expect(mic.unmute).toHaveBeenCalledOnce();
    expect(sdk.createSignal).toHaveBeenCalledTimes(2);
    act(() =>
      room.emit(
        "ParticipantAttributesChanged",
        {},
        { isAgent: true, attributes: { "lk.agent.state": "speaking" } },
      ),
    );
    expect(screen.getByText("Orbit is speaking")).toBeInTheDocument();
    await act(async () => {
      await sendTranscript(room, "How can I help?", { speaker: "agent" });
    });
    expect(screen.getByText("How can I help?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "End conversation" }));
    expect(screen.getByText("Conversation ended")).toBeInTheDocument();
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(sdk.createSignal.mock.results[1].value.close).toHaveBeenCalledOnce();
    expect(room.disconnect).toHaveBeenCalledOnce();
    expect(
      fetcher.mock.calls.some(
        ([path, options]) =>
          path === "/api/v1/voice/sessions/test-session" &&
          options.method === "DELETE",
      ),
    ).toBe(true);
    expect(
      fetcher.mock.calls.some(([path]) => path.includes("outbound-calls")),
    ).toBe(false);
  });
  it("updates user words in the same row and replaces partials with the final phrase without duplicates", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    const room = sdk.rooms[0];
    expect(
      screen.getByText("Your words appear here as you speak."),
    ).toBeInTheDocument();
    await act(async () => {
      await sendTranscript(room, "Remind me", { final: false });
    });
    const row = screen.getByText("Remind me").closest("p");
    expect(row).toHaveClass("from-user", "interim");
    await act(async () => {
      await sendTranscript(room, "Remind me to call Alex", { final: false });
    });
    expect(screen.getByText("Remind me to call Alex").closest("p")).toBe(row);
    await act(async () => {
      await sendTranscript(room, "Remind me to call Alex tomorrow.");
    });
    expect(
      screen.getByText("Remind me to call Alex tomorrow.").closest("p"),
    ).toBe(row);
    expect(row).toHaveClass("final");
    await act(async () => {
      await sendTranscript(room, "Remind me to call", { final: false });
    });
    expect(
      screen.getByText("Remind me to call Alex tomorrow."),
    ).toBeInTheDocument();
    expect(screen.getByRole("log").querySelectorAll(".from-user")).toHaveLength(
      1,
    );
    const transcriptLog = screen.getByRole("log");
    Object.defineProperty(transcriptLog, "scrollHeight", {
      configurable: true,
      value: 400,
    });
    Object.defineProperty(transcriptLog, "clientHeight", {
      configurable: true,
      value: 100,
    });
    transcriptLog.scrollTop = 10;
    fireEvent.scroll(transcriptLog);
    await act(async () => {
      await sendTranscript(room, ["Sure, ", "I can ", "help."], {
        speaker: "agent",
      });
    });
    expect(screen.getByText("Sure, I can help.")).toBeInTheDocument();
    expect(transcriptLog.scrollTop).toBe(10);
  });
  it("ignores older partial streams that finish after a final transcript", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    const room = sdk.rooms[0];
    let finish!: () => void;
    const gate = new Promise<void>((resolve) => {
      finish = resolve;
    });
    async function* oldChunks() {
      yield "Schedule";
      await gate;
      yield " the old version";
    }
    let pending!: Promise<void>;
    await act(async () => {
      pending = room.textHandlers.get("lk.transcription")(
        makeReader("line1", oldChunks(), false),
        { identity: "owner" },
      );
      await Promise.resolve();
    });
    await act(async () => {
      await sendTranscript(room, "Schedule a meeting tomorrow.");
    });
    await act(async () => {
      finish();
      await pending;
    });
    expect(
      screen.getByText("Schedule a meeting tomorrow."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Schedule the old version"),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("log").querySelectorAll(".from-user")).toHaveLength(
      1,
    );
  });
  it("streams only the latest user phrase on home and ends directly from the sphere", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    const sphere = screen.getByRole("button", {
      name: "Start conversation with Orbit",
    });
    expect(sphere).toHaveAttribute("aria-pressed", "false");
    expect(sphere.querySelector(".voice-sphere")).toHaveClass("is-floating");
    expect(sphere.querySelector(".sphere-corner")).toBeNull();
    expect(screen.getByRole("link", { name: "Orbit home" })).toHaveAttribute(
      "href",
      "#/home",
    );
    expect(screen.getByRole("link", { name: /Workspace/ })).toHaveAttribute(
      "href",
      "#/overview",
    );
    expect(
      screen.queryByRole("button", { name: "Start conversation" }),
    ).not.toBeInTheDocument();
    expect(sdk.createMic).not.toHaveBeenCalled();
    await user.click(sphere);
    await waitFor(() =>
      expect(sdk.rooms[0].localParticipant.publishTrack).toHaveBeenCalledWith(
        mic,
      ),
    );
    await act(async () => {
      await sendTranscript(sdk.rooms[0], "Remind me", { final: false });
    });
    const transcript = screen.getByLabelText("Your live transcription");
    const phrase = transcript.querySelector("p")!;
    const firstWord = phrase.querySelector("span");
    expect(phrase).toHaveTextContent("Remind me");
    await act(async () => {
      await sendTranscript(sdk.rooms[0], "Remind me to call Alex.");
      await sendTranscript(sdk.rooms[0], "I will remind you.", {
        speaker: "agent",
      });
      await sendTranscript(sdk.rooms[0], "Remind me to call", { final: false });
    });
    expect(phrase).toHaveTextContent("Remind me to call Alex.");
    expect(phrase.querySelector("span")).toBe(firstWord);
    expect(screen.queryByText("I will remind you.")).not.toBeInTheDocument();
    await act(async () => {
      await sendTranscript(sdk.rooms[0], "Tomorrow at nine.", {
        segment: "line2",
      });
    });
    expect(transcript.querySelector("p")).toHaveTextContent(
      "Tomorrow at nine.",
    );
    expect(transcript).not.toHaveTextContent("Remind me");
    expect(screen.queryByRole("log")).not.toBeInTheDocument();
    expect(
      document.querySelector(".browser-voice-controls"),
    ).not.toBeInTheDocument();
    expect(sphere).toHaveAttribute("aria-pressed", "true");
    await user.click(
      screen.getByRole("button", { name: "End conversation with Orbit" }),
    );
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(sdk.rooms[0].disconnect).toHaveBeenCalledOnce();
    expect(
      screen.queryByLabelText("Your live transcription"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    ).toHaveAttribute("aria-pressed", "false");
  });
  it("drains publishing before disconnect and waits for teardown before a rapid restart", async () => {
    const published = pending();
    sdk.publish.mockImplementationOnce(() => published.promise);
    const nextMic = {
      ...mic,
      mediaStreamTrack: {
        enabled: true,
        readyState: "live",
      } as MediaStreamTrack,
      stop: vi.fn(),
    };
    sdk.createMic.mockResolvedValueOnce(mic).mockResolvedValueOnce(nextMic);
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await waitFor(() => expect(sdk.publish).toHaveBeenCalledOnce());
    const oldRoom = sdk.rooms[0];
    await user.click(screen.getByRole("button", { name: "End conversation" }));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(mic.stop).not.toHaveBeenCalled();
    expect(oldRoom.disconnect).not.toHaveBeenCalled();
    expect(
      fetcher.mock.calls.some(([, options]) => options.method === "DELETE"),
    ).toBe(false);
    await user.click(screen.getByRole("button", { name: "Talk again" }));
    expect(sdk.createMic).toHaveBeenCalledOnce();
    await act(async () => {
      published.resolve(undefined);
    });
    await screen.findByText("Orbit is listening");
    expect(oldRoom.disconnect).toHaveBeenCalledOnce();
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(mic.stop.mock.invocationCallOrder[0]).toBeGreaterThan(
      oldRoom.disconnect.mock.invocationCallOrder[0],
    );
    expect(sdk.createMic).toHaveBeenCalledTimes(2);
    expect(sdk.rooms[1].localParticipant.publishTrack).toHaveBeenCalledWith(
      nextMic,
    );
    expect(nextMic.stop).not.toHaveBeenCalled();
  });

  it("does not close the room while an SDK unmute is still pending", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    const speaker = document.createElement("audio");
    act(() =>
      sdk.rooms[0].emit(
        "TrackSubscribed",
        {
          kind: "audio",
          mediaStreamTrack: { enabled: true, readyState: "live" },
          attach: () => speaker,
          detach: () => [speaker],
        },
        {},
        sdk.rooms[0].remoteParticipants.get("agent"),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Mute microphone" }));
    const unmuted = pending();
    mic.unmute.mockImplementationOnce(async () => {
      await unmuted.promise;
      mic.mediaStreamTrack.enabled = true;
    });
    await user.click(screen.getByRole("button", { name: "Unmute microphone" }));
    await waitFor(() => expect(mic.unmute).toHaveBeenCalled());
    await user.click(screen.getByRole("button", { name: "End conversation" }));
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(speaker.muted).toBe(true);
    expect(speaker.srcObject).toBeNull();
    expect(sdk.rooms[0].disconnect).not.toHaveBeenCalled();
    await act(async () => {
      unmuted.resolve(undefined);
    });
    await waitFor(() => expect(sdk.rooms[0].disconnect).toHaveBeenCalledOnce());
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    expect(mic.stop).toHaveBeenCalledOnce();
  });

  it("deletes late session credentials without overwriting a newer conversation", async () => {
    const original = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    const credentials = pending<Response>();
    let starts = 0;
    fetcher.mockImplementation((path: string, options: RequestInit) => {
      if (
        path.endsWith("/voice/sessions") &&
        options.method === "POST" &&
        starts++ === 0
      )
        return credentials.promise; // Simulate a committed request whose abort arrived too late.
      return original(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} presentation="page" />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() => expect(starts).toBe(1));
    await user.click(screen.getByRole("button", { name: "New session" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "New session" })).toBeEnabled(),
    );
    await act(async () => {
      credentials.resolve(
        new Response(
          JSON.stringify({
            session_id: "late-old-session",
            conversation_id: "a".repeat(32),
            url: "wss://offline.example",
            token: "old-token",
            max_duration_seconds: 600,
          }),
          { status: 201 },
        ),
      );
    });
    expect(sdk.rooms[0].connect).not.toHaveBeenCalled();
    expect(
      fetcher.mock.calls.filter(
        ([path, options]) =>
          path.endsWith("/voice/sessions/late-old-session") &&
          options.method === "DELETE",
      ),
    ).toHaveLength(1);
    await user.click(
      screen.getByRole("button", { name: "Start conversation with Orbit" }),
    );
    await waitFor(() => expect(starts).toBe(2));
    const posts = fetcher.mock.calls.filter(
      ([path, options]) =>
        path.endsWith("/voice/sessions") && options.method === "POST",
    );
    expect(JSON.parse(posts[1][1].body)).toEqual({
      conversation_id: "f".repeat(32),
    });
  });

  it("does not publish if connect resolves with a closed room", async () => {
    const original = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    fetcher.mockImplementation((path: string, options: RequestInit) => {
      if (path.endsWith("/voice/sessions") && options.method === "POST")
        sdk.rooms[0].connect.mockImplementation(async () => {
          sdk.rooms[0].state = "disconnected";
        });
      return original(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "voice connection closed",
    );
    expect(sdk.publish).not.toHaveBeenCalled();
    await waitFor(() => expect(mic.stop).toHaveBeenCalledOnce());
  });

  it("closes a late connection after cancellation without publishing or showing an error", async () => {
    const original = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    const connected = pending();
    fetcher.mockImplementation((path: string, options: RequestInit) => {
      if (path.endsWith("/voice/sessions") && options.method === "POST")
        sdk.rooms[0].connect.mockImplementation(async () => {
          await connected.promise;
          sdk.rooms[0].state = "connected";
        });
      return original(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await waitFor(() => expect(sdk.rooms[0].connect).toHaveBeenCalledOnce());
    await user.click(screen.getByRole("button", { name: "End conversation" }));
    await act(async () => {
      connected.resolve(undefined);
    });
    expect(sdk.publish).not.toHaveBeenCalled();
    expect(sdk.rooms[0].state).toBe("disconnected");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(mic.stop).toHaveBeenCalledOnce();
  });

  it("shows a speech quota failure from Orbit and ignores messages from other participants", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    const payload = new TextEncoder().encode(
      JSON.stringify({
        code: "stt_quota_exceeded",
        message:
          "ElevenLabs speech recognition has run out of quota. Update ELEVEN_API_KEY and reconnect.",
      }),
    );
    const room = sdk.rooms[0];
    act(() =>
      room.emit(
        "DataReceived",
        payload,
        { isAgent: false },
        undefined,
        "orbit.voice.error",
      ),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    act(() =>
      room.emit(
        "DataReceived",
        payload,
        room.remoteParticipants.get("agent"),
        undefined,
        "orbit.voice.error",
      ),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "run out of quota",
    );
    expect(screen.getByText("Conversation ended")).toBeInTheDocument();
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await waitFor(() => expect(mic.stop).toHaveBeenCalledOnce());
  });

  it("retrieves the speech error after the room closes before its data packet arrives", async () => {
    const original = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    fetcher.mockImplementation((path: string, options: RequestInit) => {
      if (
        path.endsWith("/voice/sessions/test-session") &&
        (!options.method || options.method === "GET")
      )
        return Promise.resolve(
          new Response(
            JSON.stringify({
              error: {
                code: "stt_quota_exceeded",
                message:
                  "ElevenLabs quota is exhausted. Update your speech API key.",
              },
            }),
          ),
        );
      return original(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    act(() => sdk.rooms[0].emit("Disconnected"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "quota is exhausted",
    );
  });

  it("ignores late speech errors after the user starts another conversation", async () => {
    const original = fetcher.getMockImplementation()! as (
      path: string,
      options: RequestInit,
    ) => Promise<Response>;
    const status = pending<Response>();
    fetcher.mockImplementation((path: string, options: RequestInit) => {
      if (
        path.endsWith("/voice/sessions/test-session") &&
        (!options.method || options.method === "GET")
      )
        return status.promise;
      return original(path, options);
    });
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    act(() => sdk.rooms[0].emit("Disconnected"));
    await user.click(screen.getByRole("button", { name: "Talk again" }));
    await screen.findByText("Orbit is listening");
    await act(async () =>
      status.resolve(
        new Response(
          JSON.stringify({
            error: {
              code: "stt_quota_exceeded",
              message: "Old session quota failure.",
            },
          }),
        ),
      ),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("Orbit is listening")).toBeInTheDocument();
  });

  it("shows microphone permission failures before requesting any session", async () => {
    sdk.createMic.mockRejectedValue(
      new DOMException("Denied", "NotAllowedError"),
    );
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Microphone access was blocked",
    );
    expect(
      fetcher.mock.calls.some(([path]) => path === "/api/v1/voice/sessions"),
    ).toBe(false);
  });
  it("stops a microphone that finishes opening after the dialog was closed", async () => {
    let resolve!: (value: typeof mic) => void;
    sdk.createMic.mockImplementation(
      () =>
        new Promise((value) => {
          resolve = value;
        }),
    );
    const user = userEvent.setup();
    const view = render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    view.unmount();
    await act(async () => resolve(mic));
    await waitFor(() => expect(mic.stop).toHaveBeenCalledOnce());
    expect(
      fetcher.mock.calls.some(([path]) => path === "/api/v1/voice/sessions"),
    ).toBe(false);
  });
  it("ends the conversation and releases the microphone when Orbit disconnects", async () => {
    const user = userEvent.setup();
    render(<BrowserVoice close={vi.fn()} />);
    await user.click(
      screen.getByRole("button", { name: "Start conversation" }),
    );
    await screen.findByText("Orbit is listening");
    act(() => sdk.rooms[0].emit("Disconnected"));
    expect(screen.getByText("Conversation ended")).toBeInTheDocument();
    expect(mic.mediaStreamTrack.enabled).toBe(false);
    await waitFor(() => expect(mic.stop).toHaveBeenCalledOnce());
  });
});
