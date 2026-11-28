import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import VoiceSphere from "./VoiceSphere";

let frame: (time: number) => void;
let reduced = false;
const context = {
  clearRect: vi.fn(),
  setTransform: vi.fn(),
  beginPath: vi.fn(),
  arc: vi.fn(
    (
      _x: number,
      _y: number,
      _radius: number,
      _start: number,
      _end: number,
    ) => {},
  ),
  stroke: vi.fn(),
  fill: vi.fn(),
  strokeStyle: "",
  fillStyle: "",
  lineWidth: 0,
};
beforeEach(() => {
  reduced = false;
  vi.spyOn(performance, "now").mockReturnValue(0);
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(
    context as unknown as CanvasRenderingContext2D,
  );
  vi.spyOn(HTMLCanvasElement.prototype, "clientWidth", "get").mockReturnValue(320);
  vi.spyOn(HTMLCanvasElement.prototype, "clientHeight", "get").mockReturnValue(240);
  vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  vi.stubGlobal(
    "requestAnimationFrame",
    vi.fn((callback) => {
      frame = callback;
      return 42;
    }),
  );
  vi.stubGlobal("cancelAnimationFrame", vi.fn());
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({
      get matches() {
        return reduced;
      },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  );
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("voice sphere lifecycle", () => {
  it("renders rings and releases the animation when the call UI closes", () => {
    const view = render(<VoiceSphere state="active" />);
    expect(context.arc).toHaveBeenCalled();
    expect(requestAnimationFrame).toHaveBeenCalledOnce();
    frame(performance.now() + 100);
    expect(requestAnimationFrame).toHaveBeenCalledTimes(2);
    view.unmount();
    expect(cancelAnimationFrame).toHaveBeenCalledWith(42);
  });
  it("renders a static sphere for reduced motion and completed calls", () => {
    reduced = true;
    const view = render(<VoiceSphere />);
    expect(context.arc).toHaveBeenCalled();
    expect(requestAnimationFrame).not.toHaveBeenCalled();
    reduced = false;
    view.rerender(<VoiceSphere state="completed" />);
    expect(requestAnimationFrame).not.toHaveBeenCalled();
  });
  it("rotates quietly without pulsing and deforms when measured audio arrives", () => {
    let level = 0;
    const signal = {
      current: {
        read: vi.fn(() => ({ level, low: level, mid: level, high: level })),
        close: vi.fn(),
      },
    };
    const view = render(
      <VoiceSphere reactive floating state="listening" signal={signal} />,
    );
    expect(view.container.querySelector(".voice-sphere")).toHaveClass(
      "is-floating",
    );
    expect(view.container.querySelector(".sphere-corner")).toBeNull();
    expect(HTMLCanvasElement.prototype.getContext).toHaveBeenCalledWith("2d", {
      alpha: true,
    });
    const radius = () =>
      Math.max(...context.arc.mock.calls.map((call) => Number(call[2])));
    const quiet = radius();
    const original = context.arc.mock.calls.map((call) => [...call]);
    context.arc.mockClear();
    frame(performance.now() + 100);
    expect(context.arc.mock.calls).not.toEqual(original);
    expect(radius()).toBeCloseTo(quiet, 2);
    level = 0.8;
    context.arc.mockClear();
    frame(performance.now() + 200);
    expect(radius()).toBeGreaterThan(quiet);
    expect(signal.current.read).toHaveBeenCalled();
    level = 0;
    context.arc.mockClear();
    frame(216);
    // A pause eases back rather than snapping directly to the silent shape.
    expect(radius()).toBeGreaterThan(quiet);
    for (let time = 316; time <= 1616; time += 100) {
      context.arc.mockClear();
      frame(time);
    }
    expect(radius()).toBeCloseTo(quiet, 2);
  });
  it("paints each display frame and preserves rotation across agent states", () => {
    const view = render(<VoiceSphere reactive floating state="listening" />);
    context.arc.mockClear();
    frame(16);
    const firstFrame = context.arc.mock.calls.map((call) => [...call]);
    context.arc.mockClear();
    frame(32);
    const secondFrame = context.arc.mock.calls.map((call) => [...call]);
    expect(secondFrame.length).toBeGreaterThan(0);
    expect(secondFrame).not.toEqual(firstFrame);
    context.arc.mockClear();
    view.rerender(<VoiceSphere reactive floating state="thinking" />);
    expect(context.arc.mock.calls).toEqual(secondFrame);
  });
  it("suspends animation when the browser tab is hidden", () => {
    render(<VoiceSphere state="active" />);
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    expect(cancelAnimationFrame).toHaveBeenCalledWith(42);
  });
  it("pulses the globe from agent audio and gently settles during pauses", () => {
    let volume = 0;
    const output = {
      current: {
        read: vi.fn(() => ({ level: volume, low: 0, mid: 0, high: 0 })),
        close: vi.fn(),
      },
    };
    const microphone = {
      current: {
        read: vi.fn(() => ({ level: 0, low: 0, mid: 0, high: 0 })),
        close: vi.fn(),
      },
    };
    const view = render(
      <VoiceSphere
        reactive
        floating
        state="speaking"
        signal={microphone}
        playbackSignal={output}
      />,
    );
    const advance = (time: number) => {
      context.arc.mockClear();
      vi.mocked(performance.now).mockReturnValue(time);
      frame(time);
    };
    const height = () => {
      const ys = context.arc.mock.calls.map((call) => call[1]);
      return Math.max(...ys) - Math.min(...ys);
    };
    const width = () => {
      const xs = context.arc.mock.calls.map((call) => call[0]);
      return Math.max(...xs) - Math.min(...xs);
    };
    for (let time = 100; time <= 800; time += 100) advance(time);
    const closed = height();
    volume = 0.65;
    for (let time = 900; time <= 1300; time += 100) advance(time);
    expect(height()).toBeGreaterThan(closed * 1.05);
    expect(width() / height()).toBeGreaterThan(0.8);
    expect(width() / height()).toBeLessThan(1.3);
    expect(microphone.current.read).not.toHaveBeenCalled();
    volume = 0;
    for (let time = 1400; time <= 2100; time += 100) advance(time);
    expect(height()).toBeLessThan(closed * 1.1);
    view.rerender(
      <VoiceSphere
        reactive
        floating
        state="listening"
        signal={microphone}
        playbackSignal={output}
      />,
    );
    for (let time = 2200; time <= 3000; time += 100) advance(time);
    expect(height()).toBeCloseTo(closed, 0);
    expect(microphone.current.read).toHaveBeenCalled();
  });
  it("emerges while thinking, keeps its path on speech, then returns and disappears", () => {
    let light: number[] | undefined;
    context.fill.mockImplementation(() => {
      if (context.fillStyle.startsWith("rgba(232,244,255,"))
        light = [...context.arc.mock.calls.at(-1)!];
    });
    const view = render(<VoiceSphere reactive floating state="listening" />);
    expect(light).toBeUndefined();
    view.rerender(<VoiceSphere reactive floating state="thinking" />);
    const advance = (time: number) => {
      light = undefined;
      vi.mocked(performance.now).mockReturnValue(time);
      frame(time);
      return light;
    };
    const distance = (point: number[]) =>
      Math.hypot(point[0] - 160, point[1] - 120);
    const emerging = advance(100)!;
    expect(emerging).toBeDefined();
    for (let time = 200; time <= 1000; time += 100) advance(time);
    const outside = light!;
    expect(distance(outside)).toBeGreaterThan(distance(emerging) * 3);
    view.rerender(<VoiceSphere reactive floating state="speaking" />);
    expect(light).toEqual(outside);
    for (let time = 1100; time <= 1400; time += 100) advance(time);
    expect(distance(light!)).toBeLessThan(distance(outside) / 3);
    for (let time = 1500; time <= 2200; time += 100) advance(time);
    expect(light).toBeUndefined();
    view.unmount();
  });
});
