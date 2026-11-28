import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createMicrophoneSignal,
  createPlaybackSignal,
} from "./microphone-signal";

let amplitude = 0;
let frequency = 1000;
const node = {
  fftSize: 1024,
  frequencyBinCount: 512,
  smoothingTimeConstant: 0,
  minDecibels: 0,
  maxDecibels: 0,
  disconnect: vi.fn(),
  getFloatTimeDomainData: vi.fn((buffer: Float32Array) => {
    for (let i = 0; i < buffer.length; i++)
      buffer[i] = amplitude * Math.sin((2 * Math.PI * frequency * i) / 48000);
  }),
  getByteFrequencyData: vi.fn((buffer: Uint8Array) => {
    buffer.fill(0);
    buffer[Math.round((frequency * 1024) / 48000)] = 255;
  }),
};
const source = { connect: vi.fn(), disconnect: vi.fn() };
const context = {
  state: "running",
  sampleRate: 48000,
  createMediaStreamSource: vi.fn(() => source),
  createAnalyser: vi.fn(() => node),
  resume: vi.fn(async () => {}),
  close: vi.fn(async () => {}),
};
beforeEach(() => {
  amplitude = 0;
  frequency = 1000;
  context.state = "running";
  vi.stubGlobal(
    "AudioContext",
    class {
      constructor() {
        return context;
      }
    },
  );
  vi.stubGlobal(
    "MediaStream",
    class {
      constructor(public tracks: MediaStreamTrack[]) {}
    },
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("real microphone analysis", () => {
  it("returns zero in silence and responds to the measured voice frequency band", () => {
    const track = { enabled: true, readyState: "live" } as MediaStreamTrack;
    const signal = createMicrophoneSignal(track);
    expect(signal.read()).toEqual({ level: 0, low: 0, mid: 0, high: 0 });
    amplitude = 0.1;
    const mid = signal.read();
    expect(mid.level).toBeGreaterThan(0);
    expect(mid.mid).toBeGreaterThan(mid.low);
    expect(mid.mid).toBeGreaterThan(mid.high);
    frequency = 4000;
    const high = signal.read();
    expect(high.high).toBeGreaterThan(high.mid);
    amplitude = 0;
    expect(signal.read()).toEqual({ level: 0, low: 0, mid: 0, high: 0 });
    signal.close();
  });
  it("ignores muted and ended tracks and closes only the analysis graph", () => {
    const track = { enabled: true, readyState: "live", stop: vi.fn() };
    const signal = createMicrophoneSignal(track as unknown as MediaStreamTrack);
    amplitude = 0.1;
    track.enabled = false;
    expect(signal.read().level).toBe(0);
    track.enabled = true;
    track.readyState = "ended";
    expect(signal.read().level).toBe(0);
    signal.close();
    signal.close();
    expect(source.disconnect).toHaveBeenCalledOnce();
    expect(node.disconnect).toHaveBeenCalledOnce();
    expect(context.close).toHaveBeenCalledOnce();
    expect(track.stop).not.toHaveBeenCalled();
  });
  it("measures existing agent audio only during audible playback, without playing or stopping it", async () => {
    let playing = false;
    const track = { enabled: true, readyState: "live", stop: vi.fn() };
    const signal = createPlaybackSignal(
      track as unknown as MediaStreamTrack,
      () => playing,
    );
    amplitude = 0.1;
    expect(signal.read().level).toBe(0);
    playing = true;
    expect(signal.read().level).toBeGreaterThan(0);
    amplitude = 0;
    expect(signal.read().level).toBe(0);
    playing = false;
    amplitude = 0.1;
    expect(signal.read().level).toBe(0);
    await signal.resume?.();
    expect(source.connect).toHaveBeenCalledOnce();
    expect(source.connect).toHaveBeenCalledWith(node);
    signal.close();
    expect(track.stop).not.toHaveBeenCalled();
    expect(signal.read().level).toBe(0);
  });
});
