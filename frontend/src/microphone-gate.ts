import type { LocalAudioTrack } from "livekit-client";

/** Serialize SDK mute changes; releasing input wins over a pending unmute. */
export class MicrophoneGate {
  private wanted = true;
  private applied = true;
  private closed = false;
  private pending: Promise<void> = Promise.resolve();

  constructor(
    private track: LocalAudioTrack,
    private changed: (enabled: boolean) => void,
  ) {
    this.applied = !track.isMuted;
  }

  setEnabled(enabled: boolean): Promise<void> {
    this.wanted = enabled && !this.closed;
    // Close the physical track synchronously, before waiting for SDK locks.
    if (!this.wanted) {
      this.track.mediaStreamTrack.enabled = false;
      if (!this.closed) this.changed(false);
    }
    const update = this.pending.then(() => this.drain());
    this.pending = update.catch(() => {});
    return update;
  }

  private async drain() {
    try {
      while (!this.closed && this.applied !== this.wanted) {
        const enabled = this.wanted;
        if (enabled) await this.track.unmute();
        else await this.track.mute();
        this.applied = enabled;
        this.track.mediaStreamTrack.enabled =
          !this.closed && this.wanted && this.applied;
      }
      if (!this.closed) {
        this.track.mediaStreamTrack.enabled = this.wanted;
        this.changed(this.wanted);
      }
    } catch (error) {
      this.wanted = false;
      this.track.mediaStreamTrack.enabled = false;
      if (!this.closed) this.changed(false);
      throw error;
    }
  }

  close() {
    this.closed = true;
    this.wanted = false;
    this.track.mediaStreamTrack.enabled = false;
    // Teardown must wait for any SDK unmute already holding the track lock.
    // The physical microphone is silenced synchronously above.
    return this.pending;
  }
}

export function spaceBelongsToControl(target: EventTarget | null) {
  return (
    target instanceof Element &&
    !!target.closest(
      'input, textarea, select, button, a, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="button"], [role="slider"], [role="combobox"], [role="menuitem"]',
    )
  );
}
