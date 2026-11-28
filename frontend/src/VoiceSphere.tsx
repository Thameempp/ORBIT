import { useEffect, useRef, type RefObject } from "react";
import type { MicrophoneSignal, VoiceLevels } from "./microphone-signal";

// The renderer samples the existing microphone analyser without requesting capture.
const particles = Array.from({ length: 1250 }, (_, index) => {
  const y = 1 - (2 * (index + 0.5)) / 1250;
  const latitude = Math.sqrt(1 - y * y);
  const angle = index * Math.PI * (3 - Math.sqrt(5));
  const x = Math.cos(angle) * latitude;
  const z = Math.sin(angle) * latitude;
  const texture = Math.sin(x * 7 + Math.cos(y * 5)) * Math.cos(y * 8 + z * 4);
  return { x, y, z, texture, size: 0.8 + (Math.sin(index * 127.1) + 1) * 0.2 };
});

export default function VoiceSphere({
  state = "idle",
  reactive = false,
  signal,
  playbackSignal,
  floating = false,
}: {
  state?: string;
  reactive?: boolean;
  signal?: RefObject<MicrophoneSignal | null>;
  playbackSignal?: RefObject<MicrophoneSignal | null>;
  floating?: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const response = useRef<VoiceLevels>({ level: 0, low: 0, mid: 0, high: 0 });
  const responseVelocity = useRef<VoiceLevels>({
    level: 0,
    low: 0,
    mid: 0,
    high: 0,
  });
  const travel = useRef(0);
  const rotation = useRef(0.35);
  const rotationSpeed = useRef<number | null>(null);
  const elapsed = useRef(0);
  const orbit = useRef({ reach: 0, velocity: 0, angle: -0.7 });
  const speakingBlend = useRef(0);

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const context = element.getContext("2d", { alpha: true });
    if (!context) return;
    const motion = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    const animated = [
      "idle",
      "connecting",
      "dialing",
      "active",
      "listening",
      "speaking",
      "thinking",
      "generating",
      "reconnecting",
      "connected",
    ].includes(state);
    let frame = 0;
    let visible = true;
    let width = 0;
    let height = 0;
    let previousAudioTime = performance.now();
    let audioPhase = travel.current;
    const levels = response.current;
    const velocity = responseVelocity.current;
    // Reuse projected points instead of allocating thousands of objects per frame.
    const points = particles.map((particle) => ({
      particle,
      x: 0,
      y: 0,
      z: 0,
      perspective: 1,
    }));
    if (reactive && !animated) {
      Object.assign(levels, { level: 0, low: 0, mid: 0, high: 0 });
      Object.assign(velocity, { level: 0, low: 0, mid: 0, high: 0 });
    }

    function paint(time: number) {
      const ctx = context!;
      ctx.clearRect(0, 0, width, height);
      const moving = animated && !motion?.matches;
      const speaking = moving && state === "speaking";
      const measured =
        reactive && moving
          ? (speaking ? playbackSignal : signal)?.current?.read()
          : undefined;
      const dt = Math.min(0.1, Math.max(0, (time - previousAudioTime) / 1000));
      previousAudioTime = time;
      speakingBlend.current +=
        ((speaking ? 1 : 0) - speakingBlend.current) *
        (1 - Math.exp(-dt / 0.25));
      if (!moving) speakingBlend.current = 0;
      for (const key of ["level", "low", "mid", "high"] as const) {
        const target = measured?.[key] || 0;
        // Keep both shape and velocity continuous across individual syllables.
        const frequency = target > levels[key] ? 24 : 10.5;
        const displacement = levels[key] - target;
        const decay = Math.exp(-frequency * dt);
        const change = (velocity[key] + frequency * displacement) * dt;
        levels[key] = target + (displacement + change) * decay;
        velocity[key] = (velocity[key] - frequency * change) * decay;
        if (levels[key] < 0.0002 && Math.abs(velocity[key]) < 0.002)
          levels[key] = velocity[key] = 0;
      }
      audioPhase +=
        (levels.level * (2.8 + speakingBlend.current * 0.6) +
          levels.low * 1.1) *
        dt;
      travel.current = audioPhase;
      const baseSpeed = reactive
        ? 0.045
        : state === "active" || state === "speaking"
          ? 0.15
          : state === "idle"
            ? 0.055
            : 0.1;
      if (moving) {
        const thinking = state === "thinking" || state === "generating";
        const targetSpeed = baseSpeed * (thinking ? 1.8 : 1);
        const speed = rotationSpeed.current ?? baseSpeed;
        rotationSpeed.current =
          speed + (targetSpeed - speed) * (1 - Math.exp(-dt / 0.45));
        rotation.current =
          (rotation.current + dt * rotationSpeed.current) % (Math.PI * 2);
        elapsed.current += dt;
      }
      const seconds = elapsed.current;
      const angle = rotation.current + (reactive ? levels.mid * 0.04 : 0);
      const breathe = reactive
        ? 1 + levels.level * (0.08 + speakingBlend.current * 0.05)
        : moving
          ? 1 +
            Math.sin(seconds * 1.4) *
              (state === "active" || state === "speaking" ? 0.025 : 0.009)
          : 1;
      const radius = Math.min(width * 0.39, height * 0.43) * breathe;
      const satellite = orbit.current;
      if (!moving) {
        satellite.reach = satellite.velocity = 0;
      } else {
        const target = state === "thinking" || state === "generating" ? 1 : 0;
        // A damped spring keeps position and velocity continuous, even if a
        // short thinking turn reverses the light before it reaches its orbit.
        const frequency = target ? 8 : 10;
        const displacement = satellite.reach - target;
        const decay = Math.exp(-frequency * dt);
        const change = (satellite.velocity + frequency * displacement) * dt;
        satellite.reach = target + (displacement + change) * decay;
        satellite.velocity = (satellite.velocity - frequency * change) * decay;
        if (
          Math.abs(satellite.reach - target) < 0.001 &&
          Math.abs(satellite.velocity) < 0.01
        ) {
          satellite.reach = target;
          satellite.velocity = 0;
        }
        if (satellite.reach > 0)
          satellite.angle = (satellite.angle + dt * 1.15) % (Math.PI * 2);
      }
      function paintOrbit(behind: boolean) {
        const reach = satellite.reach;
        if (reach < 0.002) return;
        const orbitRadius = Math.min(
          radius * 1.23,
          width * 0.46,
          height * 0.46,
        );
        const tilt = -0.4;
        const dotSize = Math.max(1.8, radius * 0.024);
        // A short fading tail follows the same tilted path as the small light.
        for (let index = 20; index >= 0; index--) {
          const phase = satellite.angle - index * 0.027 * reach;
          const depth = Math.sin(phase);
          if (depth < 0 !== behind) continue;
          const x = Math.cos(phase) * orbitRadius * reach;
          const y = depth * orbitRadius * 0.57 * reach;
          const px = width / 2 + x * Math.cos(tilt) - y * Math.sin(tilt);
          const py = height / 2 + x * Math.sin(tilt) + y * Math.cos(tilt);
          const opacity = Math.min(1, reach * 3) * (0.65 + (depth + 1) * 0.175);
          const size = dotSize * (0.4 + reach * 0.6);
          if (index) {
            ctx.beginPath();
            ctx.arc(px, py, size * (1 - index / 23) * 0.65, 0, Math.PI * 2);
            ctx.fillStyle = `rgba(61,142,255,${opacity * (1 - index / 21) ** 2 * 0.42})`;
            ctx.fill();
          } else {
            for (const [scale, alpha, color] of [
              [3.5, 0.08, "61,142,255"],
              [1.8, 0.28, "61,142,255"],
              [0.85, 1, "232,244,255"],
            ] as const) {
              ctx.beginPath();
              ctx.arc(px, py, size * scale, 0, Math.PI * 2);
              ctx.fillStyle = `rgba(${color},${opacity * alpha})`;
              ctx.fill();
            }
          }
        }
      }
      paintOrbit(true);
      const cos = Math.cos(angle),
        sin = Math.sin(angle);
      for (const point of points) {
        const { particle } = point;
        // Broad overlapping waves flow across the whole surface, with no seams
        // between low, middle and high frequency regions.
        const wave = Math.sin(
          particle.x * 2.4 + particle.y * 2.1 + particle.z * 1.6 + audioPhase,
        );
        const swell = Math.sin(
          particle.y * 3.2 - particle.z * 2 + audioPhase * 0.7,
        );
        const curl = Math.cos(
          particle.x * 3 - particle.z * 2.7 - audioPhase * 0.6,
        );
        const ripple = reactive
          ? 1 +
            wave * levels.level * 0.085 +
            swell * levels.low * 0.06 +
            curl * levels.mid * 0.04 +
            Math.sin(particle.y * 4 + particle.x * 2 + audioPhase * 1.1) *
              levels.high *
              0.02
          : 1 + Math.sin(particle.y * 9 + particle.x * 4) * 0.028;
        const flow = reactive
          ? levels.level * (0.045 + speakingBlend.current * 0.015)
          : 0;
        const localX = particle.x * ripple + swell * flow;
        const localY = particle.y * ripple + curl * flow;
        const localZ = particle.z * ripple + wave * flow;
        const x = localX * cos + localZ * sin;
        const depth = localZ * cos - localX * sin;
        const y = localY * 0.96 - depth * 0.24;
        const z = depth * 0.96 + localY * 0.24;
        const perspective = 3.4 / (3.4 - z * 0.34);
        point.x = width / 2 + x * radius * perspective;
        point.y = height / 2 + y * radius * perspective;
        point.z = z;
        point.perspective = perspective;
      }
      points.sort((a, b) => a.z - b.z);
      for (const point of points) {
        // Fade the sparse patches as they turn instead of popping rings on/off.
        const opacity =
          point.particle.texture < -0.55
            ? Math.max(0, Math.min(1, (-0.05 - point.z) / 0.2))
            : 1;
        if (!opacity) continue;
        const front = Math.max(0, Math.min(1, (point.z + 1) / 2));
        const size = Math.max(
          0.8,
          radius *
            0.018 *
            point.perspective *
            point.particle.size *
            (1 + levels.high * 0.2),
        );
        const bright = point.particle.texture > 0.05;
        ctx.beginPath();
        ctx.arc(point.x, point.y, size, 0, Math.PI * 2);
        const ringColor = floating
          ? bright
            ? "166,202,255"
            : "61,142,255"
          : "240,247,255";
        ctx.strokeStyle = `rgba(${ringColor},${opacity * (0.14 + front * (bright ? 0.8 : 0.45))})`;
        ctx.lineWidth = Math.max(0.65, size * (bright ? 0.65 : 0.35));
        ctx.stroke();
        if (bright && point.z > 0.2) {
          ctx.beginPath();
          ctx.arc(
            point.x - size * 0.13,
            point.y - size * 0.13,
            size * 0.2,
            0,
            Math.PI * 2,
          );
          ctx.fillStyle = `rgba(255,255,255,${front * 0.65 * Math.min(1, (point.z - 0.2) / 0.15)})`;
          ctx.fill();
        }
      }
      paintOrbit(false);
    }

    function tick(time: number) {
      frame = 0;
      paint(time);
      if (visible && !document.hidden && animated && !motion?.matches)
        frame = requestAnimationFrame(tick);
    }
    function stop() {
      cancelAnimationFrame(frame);
      frame = 0;
    }
    function resume() {
      if (
        visible &&
        !document.hidden &&
        animated &&
        !motion?.matches &&
        !frame
      ) {
        previousAudioTime = performance.now();
        frame = requestAnimationFrame(tick);
      }
    }
    function resize() {
      // Use layout size so CSS entrance scaling cannot lower canvas resolution.
      width = element!.clientWidth;
      height = element!.clientHeight;
      const density = Math.min(window.devicePixelRatio || 1, 2);
      element!.width = Math.round(width * density);
      element!.height = Math.round(height * density);
      context!.setTransform(density, 0, 0, density, 0, 0);
      paint(performance.now());
      resume();
    }
    function visibility() {
      if (document.hidden) stop();
      else resume();
    }
    function preference() {
      stop();
      paint(performance.now());
      resume();
    }
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    const intersection =
      typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver((entries) => {
            visible = entries[0]?.isIntersecting ?? true;
            if (visible) resume();
            else stop();
          })
        : null;
    observer?.observe(element);
    intersection?.observe(element);
    window.addEventListener("resize", resize);
    document.addEventListener("visibilitychange", visibility);
    motion?.addEventListener("change", preference);
    resize();
    return () => {
      stop();
      observer?.disconnect();
      intersection?.disconnect();
      window.removeEventListener("resize", resize);
      document.removeEventListener("visibilitychange", visibility);
      motion?.removeEventListener("change", preference);
    };
  }, [state, reactive, signal, playbackSignal, floating]);

  return (
    <div
      className={`voice-sphere state-${state}${floating ? " is-floating" : ""}`}
      aria-hidden="true"
    >
      <canvas ref={canvas} />
      {!floating && (
        <>
          <span className="sphere-corner top-left" />
          <span className="sphere-corner bottom-right" />
        </>
      )}
    </div>
  );
}
