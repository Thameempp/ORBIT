export interface VoiceLevels {
  level: number;
  low: number;
  mid: number;
  high: number;
}
export interface MicrophoneSignal {
  read: () => VoiceLevels;
  close: () => void;
  resume?: () => Promise<void>;
}
const silence = (): VoiceLevels => ({ level: 0, low: 0, mid: 0, high: 0 });

/** Read the existing call microphone locally; never play it back or open a second capture. */
export function createMicrophoneSignal(
  track: MediaStreamTrack,
): MicrophoneSignal {
  return createTrackSignal(track);
}

/** Observe the agent's existing audio without adding another playback path. */
export function createPlaybackSignal(
  track: MediaStreamTrack,
  isPlaying: () => boolean,
): MicrophoneSignal {
  return createTrackSignal(track, isPlaying);
}

function createTrackSignal(
  track: MediaStreamTrack,
  isPlaying: () => boolean = () => true,
): MicrophoneSignal {
  const context = new AudioContext();
  let source: MediaStreamAudioSourceNode | undefined;
  let analyser: AnalyserNode;
  try {
    source = context.createMediaStreamSource(new MediaStream([track]));
    analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0.65;
    analyser.minDecibels = -80;
    analyser.maxDecibels = -15;
    source.connect(analyser);
  } catch (error) {
    source?.disconnect();
    void context.close().catch(() => {});
    throw error;
  }
  const waveform = new Float32Array(analyser.fftSize);
  const frequencies = new Uint8Array(analyser.frequencyBinCount);
  let closed = false;
  void context.resume().catch(() => {});

  function band(from: number, to: number) {
    const binHz = context.sampleRate / analyser.fftSize;
    const start = Math.max(1, Math.floor(from / binHz));
    const end = Math.min(frequencies.length, Math.ceil(to / binHz));
    let energy = 0;
    for (let index = start; index < end; index++)
      energy += frequencies[index] / 255;
    return energy / Math.max(1, end - start);
  }
  return {
    read() {
      if (
        closed ||
        !isPlaying() ||
        !track.enabled ||
        track.readyState === "ended" ||
        context.state !== "running"
      )
        return silence();
      analyser.getFloatTimeDomainData(waveform);
      let squared = 0;
      for (const sample of waveform) squared += sample * sample;
      const rms = Math.sqrt(squared / waveform.length);
      const level = Math.min(1, Math.max(0, rms - 0.006) * 8);
      if (level < 0.015) return silence();
      analyser.getByteFrequencyData(frequencies);
      return {
        level,
        low: band(80, 300) * level,
        mid: band(300, 1600) * level,
        high: band(1600, 6000) * level,
      };
    },
    async resume() {
      if (!closed) await context.resume();
    },
    close() {
      if (closed) return;
      closed = true;
      source?.disconnect();
      analyser.disconnect();
      void context.close().catch(() => {});
    },
  };
}
