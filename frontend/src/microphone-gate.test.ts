import { describe, expect, it, vi } from "vitest";
import type { LocalAudioTrack } from "livekit-client";
import { MicrophoneGate } from "./microphone-gate";

function fixture() {
  const track = {
    mediaStreamTrack: { enabled: true },
    isMuted: false,
    mute: vi.fn(async () => {}),
    unmute: vi.fn(async () => {}),
  };
  const changed = vi.fn();
  const gate = new MicrophoneGate(track as unknown as LocalAudioTrack, changed);
  return { track, changed, gate };
}

describe("microphone gate", () => {
  it("silences immediately and serializes a release during a slow unmute", async () => {
    const { track, changed, gate } = fixture();
    await gate.setEnabled(false);
    let finish!: () => void;
    track.unmute.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finish = () => {
            track.mediaStreamTrack.enabled = true;
            resolve();
          };
        }),
    );
    const press = gate.setEnabled(true);
    await Promise.resolve();
    expect(track.unmute).toHaveBeenCalledOnce();
    const release = gate.setEnabled(false);
    expect(track.mediaStreamTrack.enabled).toBe(false);
    finish();
    await Promise.all([press, release]);
    expect(track.mediaStreamTrack.enabled).toBe(false);
    expect(track.mute).toHaveBeenCalledTimes(2);
    expect(changed).not.toHaveBeenCalledWith(true);
  });

  it("coalesces quick taps before the SDK begins, then permits a fresh hold", async () => {
    const { track, gate } = fixture();
    await gate.setEnabled(false);
    await Promise.all([gate.setEnabled(true), gate.setEnabled(false)]);
    expect(track.unmute).not.toHaveBeenCalled();
    await gate.setEnabled(true);
    expect(track.unmute).toHaveBeenCalledOnce();
    expect(track.mediaStreamTrack.enabled).toBe(true);
  });

  it("never reopens a stopped session after its unmute resolves", async () => {
    const { track, gate, changed } = fixture();
    await gate.setEnabled(false);
    let finish!: () => void;
    track.unmute.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finish = () => {
            track.mediaStreamTrack.enabled = true;
            resolve();
          };
        }),
    );
    const pending = gate.setEnabled(true);
    await Promise.resolve();
    const closed = gate.close();
    const settled = vi.fn();
    void closed.then(settled);
    await Promise.resolve();
    expect(settled).not.toHaveBeenCalled();
    finish();
    await Promise.all([pending, closed]);
    expect(track.mediaStreamTrack.enabled).toBe(false);
    expect(changed).not.toHaveBeenCalledWith(true);
  });

  it("fails closed if the SDK unmute fails", async () => {
    const { track, gate } = fixture();
    await gate.setEnabled(false);
    track.unmute.mockRejectedValueOnce(new Error("Device unavailable"));
    await expect(gate.setEnabled(true)).rejects.toThrow("Device unavailable");
    expect(track.mediaStreamTrack.enabled).toBe(false);
    await gate.setEnabled(true);
    expect(track.mediaStreamTrack.enabled).toBe(true);
  });
});
